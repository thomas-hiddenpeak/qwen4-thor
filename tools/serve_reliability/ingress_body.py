"""Measure a paused TLS request and check that partial frames cannot commit."""
import argparse
from contextlib import closing
import hashlib
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import sys
from tempfile import TemporaryDirectory
import threading

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_realtime.ingress_fixture import NativeIngress, certificate

BLOCK = 64 << 10
SIZE = 16 << 20
PATH = '/v1/chat/completions'


def memory(pid):
    lines = Path(f'/proc/{pid}/status').read_text().splitlines()
    return {k[:-1]: int(n) * 1024 for k, n, *_ in map(str.split, lines)
            if k in ('VmHWM:', 'VmRSS:')}


def probe(binary, directory, baseline):
    token, key = secrets.token_hex(32), secrets.token_hex(32)
    tls = certificate(directory / 'tls')
    context = ssl.create_default_context(cafile=tls['certificate'])
    progress, done, suspended = (threading.Event() for _ in range(3))
    calls = []

    class Backend(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            self.connection.settimeout(6)
            chunked = self.headers.get('Transfer-Encoding') == 'chunked'
            length = int(self.headers.get('Content-Length', 0))
            row = dict(length=length, chunked=chunked, received=0, committed=False,
                       body_seconds=self.headers.get('X-Q4T-Body-Seconds'),
                       scoped=(self.path == PATH and 'Authorization' not in self.headers
                               and self.headers.get('X-Q4T-Client-Id') == 'alpha'
                               and self.headers.get('X-Q4T-Gateway-Token') == token))
            calls.append(row)
            digest = hashlib.sha256()
            try:
                while True:
                    if chunked:
                        prefix = self.rfile.readline(32)
                        if not prefix:
                            return
                        length = int(prefix, 16)
                        if not length:
                            if self.rfile.readline(3) != b'\r\n':
                                return
                            break
                    while length:
                        part = self.rfile.read(min(length, BLOCK))
                        if not part:
                            return
                        digest.update(part)
                        row['received'] += len(part)
                        length -= len(part)
                        if row['received'] >= target:
                            progress.set()
                    if not chunked:
                        break
                    if self.rfile.read(2) != b'\r\n':
                        return
                row.update(committed=True, sha256=digest.hexdigest())
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', '2')
                self.end_headers()
                self.wfile.write(b'{}')
            finally:
                done.set()

    report = dict(ingress=hashlib.sha256(binary.read_bytes()).hexdigest(), calls=calls)
    with ThreadingHTTPServer(('127.0.0.1', 0), Backend) as server:
        with socket.socket() as temp:
            temp.bind(('127.0.0.1', 0))
            port = temp.getsockname()[1]
        thread = threading.Thread(target=server.serve_forever, args=(.05,))
        thread.start()
        gateway = None
        try:
            gateway = NativeIngress(directory / 'entry', binary, port, server.server_port,
                                    None, token, {'alpha': key}, tls,
                                    lambda: thread.is_alive() and not suspended.is_set(),
                                    body_bytes=SIZE, http_policy={'request_timeout_seconds': 90})
            pid = gateway.process.pid

            def connect():
                return HTTPSConnection('127.0.0.1', port, timeout=10, context=context)

            target = SIZE - BLOCK
            # Hold back one byte. Both gateways have the same client, TLS,
            # backend, framing and payload. Only the relay can make progress.
            payload = b'{"value":"' + b'x' * (SIZE - 12) + b'"}'
            headers = {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'}
            with closing(connect()) as conn:
                conn.connect()
                report['before'] = memory(pid)
                conn.request('POST', PATH, headers={**headers, 'Content-Length': str(SIZE)})
                conn.send(payload[:-1])
                report['streaming'] = progress.wait(.3 if baseline else 4)
                report['paused'] = memory(pid)
                report['paused_bytes'] = calls[0]['received'] if calls else 0
                conn.send(payload[-1:])
                reply = conn.getresponse()
                assert reply.status == 200 and reply.read() == b'{}' and done.wait(3)
            assert calls[0]['sha256'] == hashlib.sha256(payload).hexdigest()
            if not baseline:
                # Many irregular input chunks, a forbidden trailer, and a
                # change in controller authorization before the final byte.
                target = 2 * BLOCK
                data = payload[:target + 59]
                for case in ('valid', 'trailer', 'suspended'):
                    progress.clear()
                    done.clear()
                    with closing(connect()) as conn:
                        conn.request('POST', PATH, headers={**headers, 'Transfer-Encoding': 'chunked'})
                        for offset in range(0, len(data), 1171):
                            part = data[offset:offset + 1171]
                            conn.send(b'%x\r\n' % len(part) + part + b'\r\n')
                        assert progress.wait(3) and not calls[-1]['committed']
                        if case == 'suspended':
                            suspended.set()
                        conn.send(b'0\r\n' + (b'X-Q4T-Body-Seconds: 120\r\n'
                                              if case == 'trailer' else b'') + b'\r\n')
                        reply = conn.getresponse()
                        report[case] = reply.status
                        reply.read()
                        assert done.wait(3)
                        suspended.clear()
                assert calls[1]['sha256'] == hashlib.sha256(data).hexdigest()
                with closing(connect()) as conn:
                    conn.request('POST', PATH, b'{}', {**headers, 'X-Q4T-Body-Seconds': '90'})
                    reply = conn.getresponse()
                    report['forged'] = reply.status
                    reply.read()
                with closing(connect()) as conn:
                    done.clear()
                    conn.request('POST', PATH, [b'{}'], headers, encode_chunked=True)
                    reply = conn.getresponse()
                    assert reply.status == 200 and reply.read() == b'{}' and done.wait(3)
                assert calls[-1]['sha256'] == hashlib.sha256(b'{}').hexdigest()
            report['after'] = memory(pid)
        finally:
            if gateway is not None:
                gateway.close()
            server.shutdown()
            thread.join(3)
        assert not thread.is_alive() and gateway.process.returncode == 0
    return report


def verify(report, baseline=False):
    calls = report['calls']
    assert all(c['scoped'] for c in calls)
    assert calls[0]['length'] == calls[0]['received'] == SIZE
    assert not calls[0]['chunked'] and calls[0]['committed']
    if baseline:
        assert len(calls) == 1 and not report['streaming'] and not report['paused_bytes']
        return
    assert report['streaming'] and report['paused_bytes'] == SIZE - BLOCK
    assert report['after']['VmHWM'] - report['before']['VmHWM'] < SIZE // 2
    assert [report[k] for k in ('valid', 'trailer', 'suspended', 'forged')] == [200, 400, 503, 400]
    assert [c['committed'] for c in calls] == [True, True, False, False, True]
    assert [c['body_seconds'] for c in calls] == ['90', '90', '90', '90', None]
    assert all(c['chunked'] and c['length'] == 0 for c in calls[1:4])
    assert [c['received'] for c in calls[1:4]] == [2 * BLOCK + 59, 2 * BLOCK, 2 * BLOCK]
    assert not calls[-1]['chunked'] and calls[-1]['length'] == 2


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--baseline', action='store_true')
    args = parser.parse_args()
    if os.geteuid() == 0 or not __debug__:
        parser.error('use an unprivileged account and enabled assertions')
    with TemporaryDirectory(dir=args.output.parent) as temp:
        result = probe(args.binary.resolve(strict=True), Path(temp), args.baseline)
    with args.output.open('x') as dest:
        json.dump(result, dest, indent=2)
        dest.write('\n')
    verify(result, args.baseline)
