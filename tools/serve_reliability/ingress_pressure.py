"""Probe a private native TLS gateway under descriptor pressure, without loading a model."""
import argparse
from contextlib import closing
import hashlib
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import resource
import secrets
import socket
import ssl
import sys
from tempfile import TemporaryDirectory
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_realtime.ingress_fixture import NativeIngress, certificate


def switches(pid):
    # Only the listener thread. A blocked stream worker cannot satisfy this check.
    lines = Path(f'/proc/{pid}/task/{pid}/status').read_text().splitlines()
    return int(next(v for v in lines if v.startswith('voluntary_ctxt_switches:')).split()[1])


def probe(binary, directory):
    token = secrets.token_hex(32)
    key = secrets.token_hex(32)
    calls = []
    finish = threading.Event()
    tls = certificate(directory / 'tls')
    context = ssl.create_default_context(cafile=tls['certificate'])

    class Backend(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *_):
            pass

        def begin(self, media):
            self.rfile.read(int(self.headers.get('Content-Length', 0)))
            calls.append(dict(method=self.command, path=self.path,
                              lane="data" if self.server is server else "control",
                              scoped=self.headers.get('X-Q4T-Client-Id') == 'alpha',
                              token_matches=self.headers.get('X-Q4T-Gateway-Token') == token,
                              authorization_removed='Authorization' not in self.headers))
            self.send_response(200)
            self.send_header('Content-Type', media)
            self.send_header('Connection', 'close')
            self.close_connection = True

        def do_POST(self):
            self.begin('text/event-stream')
            self.end_headers()
            self.wfile.write(b'data: {"open":true}\n\n')
            self.wfile.flush()
            if finish.wait(5):
                self.wfile.write(b'data: [DONE]\n\n')

        def do_GET(self):
            self.begin('application/json')
            body = b'{"object":"list","data":[]}'
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    report = dict(ingress=hashlib.sha256(binary.read_bytes()).hexdigest(), backend=calls)
    with (ThreadingHTTPServer(('127.0.0.1', 0), Backend) as server,
          ThreadingHTTPServer(('127.0.0.1', 0), Backend) as operations):
        threads = [threading.Thread(target=backend.serve_forever, args=(0.05,))
                   for backend in (server, operations)]
        for thread in threads:
            thread.start()
        try:
            with socket.socket() as temporary:
                temporary.bind(('127.0.0.1', 0))
                port = temporary.getsockname()[1]
            gateway = NativeIngress(directory / 'entry', binary, port, server.server_port,
                                    operations.server_port, token, {'alpha': key}, tls,
                                    lambda: all(t.is_alive() for t in threads))
            proc = gateway.process
            try:
                report['pid'] = proc.pid
                original = resource.prlimit(proc.pid, resource.RLIMIT_NOFILE)

                def restrict(count):
                    resource.prlimit(proc.pid, resource.RLIMIT_NOFILE, (count, original[1]))
                    if resource.prlimit(proc.pid, resource.RLIMIT_NOFILE)[0] != count:
                        raise RuntimeError('descriptor limit not applied')

                def connection():
                    return HTTPSConnection('127.0.0.1', port, timeout=4, context=context)

                headers = {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'}
                with closing(connection()) as stream:
                    stream.request('POST', '/v1/chat/completions', '{"stream":true}', headers)
                    response = stream.getresponse()
                    report['stream_status'] = response.status
                    report['first_event'] = response.readline().strip().decode()
                    restrict(3)
                    with socket.create_connection(('127.0.0.1', port), timeout=4) as queued:
                        start = switches(proc.pid)
                        time.sleep(0.3)
                        report['listener_yields'] = switches(proc.pid) - start
                        finish.set()
                        report['stream_tail'] = response.read().strip().decode()
                        # poll() itself cannot accept even the existing two entries.
                        restrict(0)
                        time.sleep(0.3)
                        report['survived_zero'] = proc.poll() is None
                        if report['survived_zero']:
                            restrict(original[0])
                            with closing(connection()) as client:
                                client.sock = context.wrap_socket(queued, server_hostname='127.0.0.1')
                                client.request('GET', '/v1/models', headers=headers)
                                retry = client.getresponse()
                                report['queued'] = [retry.status, json.loads(retry.read())]
                            with closing(connection()) as client:
                                client.request('GET', '/v1/models',
                                               headers={'Authorization': 'Bearer ' + secrets.token_hex(32)})
                                denied = client.getresponse()
                                denied.read()
                                report['unauthorized'] = denied.status
                            report['same_process'] = proc.poll() is None and proc.pid == report['pid']
                            restrict(0)
                            time.sleep(0.15)
                            report['alive_before_stop'] = proc.poll() is None
            finally:
                finish.set()
                gateway.close()
                report['exit'] = proc.returncode
        finally:
            server.shutdown()
            operations.shutdown()
            for thread in threads:
                thread.join(2)
            if any(t.is_alive() for t in threads):
                raise RuntimeError('fixture backend did not stop')
    with socket.socket() as released:
        released.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        released.bind(('127.0.0.1', port))
    report['port_released'] = True
    return report


def verify(row):
    if (row['listener_yields'] < 2 or not row['survived_zero'] or not row['same_process']
            or not row['alive_before_stop'] or row['exit'] != 0 or not row['port_released']):
        raise ValueError('gateway exited, busy-looped or did not drain')
    if (row['stream_status'] != 200 or row['first_event'] != 'data: {"open":true}'
            or row['stream_tail'] != 'data: [DONE]' or row['unauthorized'] != 401
            or row['queued'] != [200, {'object': 'list', 'data': []}]):
        raise ValueError('stream, backlog or authorization mismatch')
    if row['backend'] != [dict(path=path, method=method, lane=lane, scoped=True, token_matches=True,
                               authorization_removed=True) for method, path, lane in (
                                   ('POST', '/v1/chat/completions', 'data'),
                                   ('GET', '/v1/models', 'control'))]:
        raise ValueError('unexpected forwarding, identity or replay')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error('use an unprivileged test account')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.output.parent) as directory:
        report = probe(args.binary.resolve(strict=True), Path(directory))
    with args.output.open('x') as handle:
        json.dump(report, handle, indent=2)
        handle.write('\n')
    verify(report)


if __name__ == '__main__':
    main()
