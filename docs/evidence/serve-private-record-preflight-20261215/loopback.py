"""Exercise the registered HTTPS reader solely against a temporary local TLS peer."""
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
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PROBE = ROOT / 'tools/serve_responses/private_record_probe.py'
PACKAGE = HERE.parent / 'serve-runtime-safety-release-20261215/registration/packages.json'


def digest(data):
    return sha256(data).hexdigest()


class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        peer = self.server
        auth = self.headers.get_all('Authorization', [])
        present = bool(auth)
        if self.path != peer.route or (present and auth != ['Bearer ' + peer.token]):
            peer.invalid = True
            return
        case = peer.case
        status = 200 if present else 401
        if case == 'public':
            status = 200
        elif case == 'refused' and present:
            status = 403
        elif case == 'forbidden':
            status = 403
        elif case == 'redirect':
            status = 302
        peer.calls.append([status, present])
        if case == 'timeout':
            time.sleep(.45)
        data = peer.payload if status == 200 else peer.private_error
        if case == 'echo' and present:
            data += peer.token.encode()
        try:
            self.send_response(status)
            if status == 302:
                self.send_header('Location', '/different')
            self.send_header('Content-Type', 'text/plain')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except OSError:
            if case != 'timeout':
                peer.invalid = True


def run(out, private):
    pkg = json.loads(PACKAGE.read_bytes())['primary']
    engine = Path(pkg['package']) / 'engine/q4t'
    assert digest(engine.read_bytes()) == pkg['binary']
    cert, key = private / 'ca.pem', private / 'key.pem'
    subprocess.run(['/usr/bin/openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                    '-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1',
                    '-keyout',str(key),'-out',str(cert)], check=True, capture_output=True, timeout=12)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    with HTTPServer(('127.0.0.1', 0), Endpoint) as peer:
        peer.socket = ctx.wrap_socket(peer.socket, server_side=True)
        port = peer.server_port
        peer.route = '/private/' + secrets.token_hex(8)
        peer.token = secrets.token_urlsafe(32)
        peer.payload = ('授权材料 ' + secrets.token_hex(64)).encode()
        peer.private_error = secrets.token_hex(64).encode()
        peer.invalid = False
        result = dict(engine=pkg['binary'], package=pkg['manifest_sha256'], reader=digest(PROBE.read_bytes()),
                      model_starts=0, external_requests=0, live_accounts=0, cases={})
        thread = threading.Thread(target=peer.serve_forever, args=(.05,), daemon=True)
        thread.start()

        def exercise(name, expected, expected_calls):
            peer.case, peer.calls = name, []
            policy = dict(version=1, endpoint=f'https://127.0.0.1:{port}' + peer.route,
                          scopes=['client:alpha'], fetch=dict(ports=[port], allowed_hosts=['127.0.0.1'],
                          public_networks=False, allowed_networks=['127.0.0.1/32'], allow_http=False,
                          max_redirects=0, timeout_ms=130 if name == 'timeout' else 2000, ca_file=str(cert)))
            policy_path, review_path = private / 'policy.json', private / 'review.json'
            raw = json.dumps(policy).encode()
            policy_path.write_bytes(raw)
            review = dict(version=1, scope='client:alpha', bearer=peer.token,
                          policy_sha256=digest(raw), engine_sha256=pkg['binary'],
                          ca_sha256=digest(cert.read_bytes()), record_sha256=digest(peer.payload))
            if name == 'wrong_scope':
                review['scope'] = 'client:beta'
            if name == 'mismatch':
                review['record_sha256'] = digest(b'unrelated')
            review_path.write_text(json.dumps(review))
            args = [sys.executable, '-IB', str(PROBE), '--engine', str(engine),
                    '--policy', str(policy_path), '--review', str(review_path)]
            if name != 'offline':
                args.append('--read')
            process = subprocess.run(args, capture_output=True, timeout=16)
            transcript = process.stdout + process.stderr
            assert not process.stderr
            assert all(marker not in transcript for marker in (peer.token.encode(), peer.payload,
                       peer.private_error, peer.route.encode(), review['record_sha256'].encode()))
            record = json.loads(process.stdout)
            result['cases'][name] = dict(calls=peer.calls, code=process.returncode, result=record)
            out.write_text(json.dumps(result, indent=2) + '\n')
            assert not peer.invalid
            assert record == dict(status=expected, automatic_retry=False), (name,record)
            assert process.returncode == (0 if name in ('offline','matched') else 1)
            assert peer.calls == expected_calls, (name, peer.calls)
            print(name, expected, len(peer.calls), flush=True)

        try:
            denied = [[401,False]]
            pair = denied + [[200,True]]
            exercise('offline', 'binding_checked', [])
            exercise('wrong_scope', 'preflight_failed', [])
            exercise('matched', 'record_matched', pair)
            exercise('public', 'anonymous_denial_unconfirmed', [[200,False]])
            exercise('forbidden', 'anonymous_denial_unconfirmed', [[403,False]])
            exercise('redirect', 'anonymous_denial_unconfirmed', [[302,False]])
            exercise('refused', 'authorized_read_failed', denied + [[403,True]])
            exercise('mismatch', 'record_mismatch', pair)
            exercise('echo', 'authorized_read_failed', pair)
            exercise('timeout', 'anonymous_denial_unconfirmed', denied)
        finally:
            peer.shutdown()
            thread.join(timeout=2)
            assert not thread.is_alive()
        assert not peer.invalid
        return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    assert not args.output.exists()
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
        result = run(args.output, Path(temp))
    assert not Path(temp).exists()
    result['private_directory_removed'] = True
    args.output.write_text(json.dumps(result, indent=2) + '\n')
