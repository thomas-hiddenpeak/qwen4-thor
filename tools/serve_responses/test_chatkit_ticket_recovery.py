"""Native TLS admission for a browser retaining its original managed ticket."""
import base64
import hashlib
import hmac
from http import client, server
import os
from pathlib import Path
import secrets
import ssl
import tempfile
import threading
import time
import unittest
from unittest import mock
import uuid

from tools.serve_realtime.ingress_fixture import NativeIngress, certificate, unused_operations_port
from tools.serve_recovery import binding


SIGNER = 'Q4T_MANAGED_CLIENT_TICKET_KEY_FILE'


class ManagedChatKitTests(unittest.TestCase):
    def test_launch_path_is_service_scoped_and_clears_inherited_overrides(self):
        state, service = Path('/private/test-state'), str(uuid.uuid4())
        with mock.patch.dict(os.environ, {SIGNER: '/incorrect'}):
            first = binding.chatkit_environment(state, service)[SIGNER]
            self.assertEqual(first, binding.chatkit_environment(state, service)[SIGNER])
            self.assertEqual(Path(first).parent, state)
            self.assertNotEqual(first, binding.chatkit_environment(state, str(uuid.uuid4()))[SIGNER])
            self.assertNotIn(SIGNER, binding.chatkit_environment(None, service))

    @unittest.skipUnless(os.environ.get('Q4T_INGRESS'), 'requires the native ingress binary')
    def test_retained_browser_ticket_and_live_key_rotation_over_tls(self):
        binary = Path(os.environ['Q4T_INGRESS']).resolve(strict=True)
        output = Path(os.environ.get('Q4T_TEST_OUTPUT_DIR', '.q4t-work/chatkit'))
        output.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            root = Path(tmp).resolve()
            tls = certificate(root/'tls')
            context = ssl.create_default_context(cafile=tls['certificate'])
            state = binding.chatkit_environment(root, str(uuid.uuid4()))[SIGNER]
            signing_key = secrets.token_bytes(32)
            with os.fdopen(os.open(state, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as f:
                f.write(signing_key)
            original_key = secrets.token_hex(32)
            issuer = hashlib.sha256(original_key.encode()).hexdigest()
            payload = f'cksec_q4t2.alpha.{int(time.time()) + 300}.{secrets.token_hex(32)}'
            mac = hmac.digest(signing_key, f'q4t.chatkit.client_secret.v2/{issuer}/{payload}'.encode(), 'sha256')
            ticket = payload + '.' + base64.urlsafe_b64encode(mac).decode().rstrip('=')
            forwards = []

            class Peer(server.BaseHTTPRequestHandler):
                def log_message(self, *_):
                    pass

                def do_POST(self):
                    self.rfile.read(int(self.headers.get('Content-Length', 0)))
                    browser = self.path == '/v1/chatkit'
                    forwards.append((
                        self.headers.get('X-Q4T-Client-Id') == 'alpha',
                        self.headers.get('X-Q4T-Gateway-Token') == self.server.generation,
                        not browser or self.headers.get('Authorization') ==
                        f'Q4T-ChatKit {issuer} Bearer {ticket}'))
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', '2')
                    self.end_headers()
                    self.wfile.write(b'{}')

            with server.ThreadingHTTPServer(('127.0.0.1', 0), Peer) as backend:
                thread = threading.Thread(target=backend.serve_forever, daemon=True)
                thread.start()
                try:
                    rotated = secrets.token_hex(32)
                    missing = str(root/'separate-service-key')
                    cases = [(original_key, state, 200), (original_key, state, 200),
                             (rotated, state, 401), (original_key, missing, 401)]
                    for index, (active, signer, expected) in enumerate(cases):
                        with self.subTest(generation=index), mock.patch.dict(os.environ, {SIGNER: signer}):
                            port = unused_operations_port(0, backend.server_port)
                            backend.generation = secrets.token_hex(32)
                            gateway = NativeIngress(root/str(index), binary, port, backend.server_port,
                                None, backend.generation, {'alpha': active}, tls, lambda: True)
                            try:
                                for path, bearer, status in [('/v1/chatkit', ticket, expected),
                                        ('/v1/chat/completions', active, 200)]:
                                    conn = client.HTTPSConnection('127.0.0.1', port, context=context, timeout=5)
                                    try:
                                        conn.request('POST', path, b'{}', headers={
                                            'Authorization': 'Bearer ' + bearer, 'Content-Type': 'application/json'})
                                        res = conn.getresponse()
                                        res.read()
                                        self.assertEqual(res.status, status)
                                    finally:
                                        conn.close()
                            finally:
                                gateway.close()
                    self.assertEqual(forwards, [(True, True, True)] * 6)
                    self.assertFalse(Path(missing).exists())
                finally:
                    backend.shutdown()
                    thread.join(5)
