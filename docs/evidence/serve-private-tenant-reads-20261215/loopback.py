"""Exercise the installed reader on a temporary local two-tenant HTTPS endpoint."""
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
RELEASE = HERE.parent / 'serve-runtime-safety-release-20261215'
PROBE = ROOT / 'tools/serve_responses/private_record_probe.py'


def digest(raw):
    return sha256(raw).hexdigest()


class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        peer = self.server
        auth = self.headers.get_all('Authorization', [])
        identity = next((k for k, token in peer.tokens.items() if auth == ['Bearer ' + token]), None)
        if self.path != peer.route or (auth and not identity):
            peer.invalid = True
            return
        key = identity
        status = 200 if identity else 401
        if peer.case == 'shared_public' and not identity:
            status, key = 200, 'a'
        elif peer.case == 'cached_a' and identity == 'b':
            key = 'a'
        elif peer.case == 'cached_b' and len(peer.calls) == 3:
            key = 'b'
        elif peer.case == 'lost_denial' and len(peer.calls) == 4:
            status, key = 200, 'a'
        elif peer.case == 'denied_b' and identity == 'b':
            status = 403
        elif peer.case == 'redirect_b' and identity == 'b':
            status = 302
        data = peer.records[key] if status == 200 else peer.private_error
        if peer.case == 'other_token' and identity == 'b':
            data += peer.tokens['a'].encode()
        peer.calls.append([identity, status])
        try:
            self.send_response(status)
            if status == 302:
                self.send_header('Location', '/different')
            self.send_header('Content-Type', 'text/plain')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except OSError:
            peer.invalid = True


def run(private):
    pkg = json.loads((RELEASE / 'registration/packages.json').read_bytes())['primary']
    engine = Path(pkg['package']) / 'engine/q4t'
    assert digest(engine.read_bytes()) == pkg['binary']
    cert, key = private / 'ca.pem', private / 'key.pem'
    subprocess.run(['/usr/bin/openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                    '-days', '1', '-subj', '/CN=localhost', '-addext', 'subjectAltName=IP:127.0.0.1',
                    '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True, timeout=12)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    with HTTPServer(('127.0.0.1', 0), Endpoint) as peer:
        peer.socket = ctx.wrap_socket(peer.socket, server_side=True)
        port = peer.server_port
        peer.route = '/records/' + secrets.token_hex(8)
        peer.tokens = {k: secrets.token_urlsafe(32) for k in 'ab'}
        peer.records = {'a': (RELEASE / 'issued.json').read_bytes(),
                        'b': (HERE.parent / 'serve-provider-pages-20261215/all.log').read_bytes()}
        peer.private_error = secrets.token_hex(48).encode()
        peer.invalid = False
        result = dict(engine=pkg['binary'], package=pkg['manifest_sha256'],
                      reader=digest(PROBE.read_bytes()), model_starts=0, external_requests=0,
                      live_accounts=0, records={k: digest(v) for k, v in peer.records.items()},
                      cases={})
        policy_path = private / 'policy'
        policy = dict(version=1, endpoint=f'https://127.0.0.1:{port}' + peer.route,
                      scopes=['client:a', 'client:b'], fetch=dict(ports=[port],
                      allowed_hosts=['127.0.0.1'], public_networks=False,
                      allowed_networks=['127.0.0.1/32'], allow_http=False,
                      max_redirects=0, timeout_ms=2000, ca_file=str(cert)))
        policy_path.write_text(json.dumps(policy))
        thread = threading.Thread(target=peer.serve_forever, args=(.05,), daemon=True)
        thread.start()

        def exercise(name, state, expected):
            peer.case, peer.calls = name, []
            for who in 'ab':
                review = dict(version=1, scope='client:' + who, bearer=peer.tokens[who],
                              policy_sha256=digest(policy_path.read_bytes()), engine_sha256=pkg['binary'],
                              ca_sha256=digest(cert.read_bytes()), record_sha256=result['records'][who])
                if who == 'b' and name == 'wrong_scope':
                    review['scope'] = 'client:other'
                (private / who).write_text(json.dumps(review))
            args = [sys.executable, '-IB', str(PROBE), '--engine', str(engine),
                    '--policy', str(policy_path), '--review', str(private / 'a')]
            if name != 'single':
                args.extend(['--peer-review', str(private / 'b')])
            if name != 'offline':
                args.append('--read')
            proc = subprocess.run(args, capture_output=True, timeout=30)
            assert not peer.invalid and proc.stderr == b''
            assert not any(x in proc.stdout for x in (
                peer.route.encode(), peer.private_error, *peer.records.values(),
                *(s.encode() for s in [*peer.tokens.values(), *result['records'].values()])))
            outcome = json.loads(proc.stdout)
            assert outcome == dict(status=state, automatic_retry=False), name
            assert proc.returncode == (0 if name in ('offline', 'single', 'paired') else 1), name
            assert peer.calls == expected, (name, peer.calls)
            result['cases'][name] = dict(calls=peer.calls, code=proc.returncode, result=outcome)
            print(name, state, len(peer.calls), flush=True)

        try:
            ok = [[None, 401], ['a', 200], ['b', 200], ['a', 200], [None, 401]]
            exercise('offline', 'tenant_bindings_checked', [])
            exercise('wrong_scope', 'preflight_failed', [])
            exercise('single', 'record_matched', ok[:2])
            exercise('paired', 'tenant_records_matched', ok)
            exercise('shared_public', 'anonymous_denial_unconfirmed', [[None, 200]])
            exercise('cached_a', 'tenant_record_crossover', ok[:3])
            exercise('cached_b', 'tenant_record_crossover', ok[:4])
            exercise('lost_denial', 'final_anonymous_denial_unconfirmed', ok[:-1] + [[None, 200]])
            exercise('denied_b', 'authorized_read_failed', ok[:2] + [['b', 403]])
            exercise('redirect_b', 'authorized_read_failed', ok[:2] + [['b', 302]])
            exercise('other_token', 'invalid_record', ok[:3])
        finally:
            peer.shutdown()
            thread.join(timeout=2)
        assert not thread.is_alive() and not peer.invalid
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    output = parser.parse_args().output
    os.umask(0o077)
    assert not output.exists()
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        record = run(Path(temp))
    assert not Path(temp).exists()
    record['private_directory_removed'] = True
    output.write_text(json.dumps(record, indent=2) + '\n')
