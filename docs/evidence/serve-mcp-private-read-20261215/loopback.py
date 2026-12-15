"""Inspect rev786's real MCP worker on a private, ephemeral TLS server."""
import argparse
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
import tempfile
import threading

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
STAGE = HERE.parent/'serve-reader-provider-release-20261215'
PROGRAM = ROOT/'tools/serve_responses/private_mcp_probe.py'
RECORDS = dict(a=STAGE/'issued.json', b=STAGE/'registration/conditions.json')


def digest(raw):
    return sha256(raw).hexdigest()


def tools(who):
    return [dict(name=name, inputSchema=dict(type='object', properties={}),
                 annotations=dict(readOnlyHint=True))
            for name in ('receipt_' + who, 'project_index')]


class Peer(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, body=None):
        data = json.dumps(body, ensure_ascii=False).encode() if body is not None else b''
        self.send_response(status)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Content-Type', 'application/json')
        self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        s = self.server
        try:
            assert self.path == s.route and len(s.events) < 40
            credentials = self.headers.get_all('Authorization', [])
            who = next((w for w, secret in s.tokens.items()
                        if credentials == ['Bearer ' + secret]), '-')
            assert not credentials or who != '-'
            n = int(self.headers['Content-Length'])
            assert 0 < n <= 65536
            rpc = json.loads(self.rfile.read(n))
            assert rpc['jsonrpc'] == '2.0'
            method = rpc['method']
            args = rpc.get('params', {})
            if method == 'initialize':
                if who == '-':
                    status = 403 if len(s.events) == 1 else 401
                    if s.case == 'outage' or (s.case == 'after' and len(s.events) >= 9):
                        status = 502
                    if s.case != 'public':
                        s.events.append('-:' + str(status))
                        return self.reply(status, dict(message=s.private_error))
                s.events.append(who + ':init')
                value = dict(protocolVersion='2025-06-18', capabilities=dict(tools={}, resources={}),
                             serverInfo=dict(name='records', version='1'))
            elif method == 'notifications/initialized':
                s.events.append(who + ':ready')
                return self.reply(202)
            elif method == 'tools/list':
                values = tools(who)
                if args == {}:
                    s.events.append(who + ':page1')
                    value = dict(tools=values[:1], nextCursor=s.cursors[who])
                else:
                    assert args == dict(cursor=s.cursors[who])
                    s.events.append(who + ':page2')
                    if s.case == 'schema':
                        values[1]['annotations']['readOnlyHint'] = False
                    value = dict(tools=values[1:])
                    if s.case == 'loop':
                        value['nextCursor'] = s.cursors[who]
            elif method == 'resources/read':
                assert who in s.tokens and args == dict(uri=s.uri)
                s.events.append(who + ':read')
                if s.case == 'lost':
                    self.close_connection = True
                    return
                if s.case == 'rpc':
                    return self.reply(200, dict(jsonrpc='2.0', id=rpc['id'],
                                      error=dict(code=-32002, message=s.private_error)))
                owner = who
                if s.case == 'cross_b' and who == 'b':
                    owner = 'a'
                if s.case == 'cross_a' and who == 'a' and s.events.count('a:read') == 2:
                    owner = 'b'
                body = s.data[owner]
                if s.case == 'echo':
                    body = s.tokens['b']
                if s.case == 'changed':
                    body += '!'
                item = dict(uri=s.uri + ('-other' if s.case == 'wrong_uri' else ''),
                            mimeType='application/json', text=body)
                value = dict(contents=[item] * (2 if s.case == 'extra' else 1))
            else:
                raise ValueError('unexpected operation')
            self.reply(200, dict(jsonrpc='2.0', id=rpc['id'], result=value))
        except Exception:
            s.invalid = True
            self.close_connection = True


def run(tmp):
    role = json.loads((STAGE/'registration/packages.json').read_bytes())['primary']
    engine = Path(role['package'])/'engine/q4t'
    with engine.open('rb') as f:
        assert sha256(f.read()).hexdigest() == role['binary']
    assert digest((engine.parents[1]/'manifest.json').read_bytes()) == role['manifest_sha256']
    cert, key = tmp/'ca.pem', tmp/'key.pem'
    subprocess.run(['/usr/bin/openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                    '-days', '1', '-subj', '/CN=localhost', '-addext', 'subjectAltName=IP:127.0.0.1',
                    '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True, timeout=10)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    report = dict(engine=role['binary'], manifest=role['manifest_sha256'],
                  program=digest(PROGRAM.read_bytes()), records={k: digest(v.read_bytes())
                  for k, v in RECORDS.items()}, live_accounts=0, external_requests=0, model_starts=0, cases={})
    with HTTPServer(('127.0.0.1', 0), Peer) as s:
        s.socket = context.wrap_socket(s.socket, server_side=True)
        port = s.server_port
        s.route = '/' + secrets.token_hex(21)
        s.uri = 'project://receipt/' + secrets.token_hex(15)
        s.tokens = {w: secrets.token_hex(32) for w in 'ab'}
        s.cursors = {w: secrets.token_hex(32) for w in 'ab-'}
        s.private_error = secrets.token_hex(26)
        s.data = {w: f.read_text() for w, f in RECORDS.items()}
        s.invalid = False
        policy = tmp/'policy'
        endpoint = f'https://127.0.0.1:{port}' + s.route
        target = dict(url=endpoint, kind='connector_id', id='connector_googledrive',
                      generation='fixed', scopes=['client:a', 'client:b'])
        policy.write_text(json.dumps(dict(version=1, targets=[target], fetch=dict(
            allowed_hosts=['127.0.0.1'], ports=[port], public_networks=False,
            allowed_networks=['127.0.0.1/32'], max_redirects=0, timeout_ms=2500,
            ca_file=str(cert), allow_http=False))))
        thread = threading.Thread(target=s.serve_forever, args=(.05,), daemon=True)
        thread.start()

        def example(name, expected):
            s.case = name
            s.events = []
            for w in 'ab':
                catalog = json.dumps(list(reversed(tools(w))), ensure_ascii=False,
                                     sort_keys=True, separators=(',', ':')).encode()
                data = dict(version=1, uri=s.uri, connector_id=target['id'], generation='fixed',
                            scope='client:' + w, bearer=s.tokens[w], engine_sha256=role['binary'],
                            policy_sha256=digest(policy.read_bytes()), ca_sha256=digest(cert.read_bytes()),
                            record_sha256=report['records'][w], catalog_sha256=digest(catalog))
                if w == 'b' and name == 'unapproved':
                    data['scope'] = 'client:unreviewed'
                (tmp/w).write_text(json.dumps(data))
            args = [sys.executable, '-IB', PROGRAM, '--engine', engine,
                    '--policy', policy, '--review', tmp/'a']
            if name != 'single':
                args += ['--peer-review', tmp/'b']
            if name != 'offline':
                args += ['--read']
            proc = subprocess.run(args, capture_output=True, timeout=20)
            assert not s.invalid and not proc.stderr and len(proc.stdout) <= 128
            for text in (s.route, s.uri, *s.tokens.values(), *s.cursors.values(),
                         *s.data.values(), *report['records'].values(), s.private_error):
                assert text.encode() not in proc.stdout
            outcome = json.loads(proc.stdout)
            print(name, outcome['status'], len(s.events), flush=True)
            assert outcome == dict(status=expected, automatic_retry=False), (name, s.events)
            assert proc.returncode == (0 if name in ('single', 'paired', 'offline') else 1)
            report['cases'][name] = dict(events=s.events, status=outcome['status'], rc=proc.returncode)

        try:
            for name, expected in (
                    ('offline', 'mcp_binding_checked'), ('unapproved', 'preflight_failed'),
                    ('single', 'mcp_record_matched'), ('paired', 'mcp_tenant_records_matched'),
                    ('outage', 'anonymous_denial_unconfirmed'), ('public', 'anonymous_denial_unconfirmed'),
                    ('schema', 'catalog_mismatch'), ('loop', 'catalog_unavailable'),
                    ('wrong_uri', 'resource_binding_mismatch'), ('extra', 'resource_binding_mismatch'),
                    ('changed', 'record_mismatch'), ('echo', 'invalid_record'),
                    ('cross_a', 'tenant_record_crossover'), ('cross_b', 'tenant_record_crossover'),
                    ('rpc', 'authorized_read_failed'), ('lost', 'preflight_failed'),
                    ('after', 'final_anonymous_denial_unconfirmed')):
                example(name, expected)
        finally:
            s.shutdown()
            thread.join(timeout=2)
        assert not thread.is_alive() and not s.invalid
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True, type=Path)
    output = parser.parse_args().output
    os.umask(0o077)
    assert __debug__ and not output.exists()
    with tempfile.TemporaryDirectory(dir=output.parent) as private:
        observed = run(Path(private))
    assert not Path(private).exists()
    observed['private_directory_removed'] = True
    output.write_text(json.dumps(observed, indent=2) + '\n')
