"""Exercise a published attachment's original HTTP descriptors across native gateway generations."""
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


@unittest.skipUnless(os.environ.get('Q4T_INGRESS'), 'requires the native ingress binary')
class AttachmentIngressTest(unittest.TestCase):
    def test_original_upload_header_and_preview_url_across_replacement(self):
        binary = Path(os.environ['Q4T_INGRESS']).resolve(strict=True)
        output = Path(os.environ.get('Q4T_TEST_OUTPUT_DIR', '.q4t-work/chatkit'))
        output.mkdir(parents=True, exist_ok=True)
        png = (Path(__file__).resolve().parents[2] / 'tests/fixtures/file_images/original.png').read_bytes()
        client_key = secrets.token_hex(32)
        issuer = hashlib.sha256(client_key.encode()).hexdigest()
        signing_key = secrets.token_bytes(32)
        expiry = int(time.time()) + 180

        def issue(prefix):
            payload = f'{prefix}q4t2.alpha.{expiry}.{secrets.token_hex(32)}'
            signature = hmac.digest(signing_key, f'q4t.chatkit.client_secret.v2/{issuer}/{payload}'.encode(), 'sha256')
            return payload + '.' + base64.urlsafe_b64encode(signature).decode().rstrip('=')

        upload, preview = issue('ckup_'), issue('ckpv_')
        route = '/v1/chatkit/attachments/cksess_' + secrets.token_hex(32) + '/file_' + secrets.token_hex(16)
        public_preview = route + '/preview?ticket=' + preview
        packets = []

        class Peer(server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def answer(self):
                body = bytearray()
                if self.headers.get('transfer-encoding', '').lower() == 'chunked':
                    while length := int(self.rfile.readline(64).strip(), 16):
                        if not 0 < length <= len(png) - len(body):
                            raise ValueError('Unexpected attachment length')
                        body.extend(self.rfile.read(length))
                        if self.rfile.read(2) != b'\r\n':
                            raise ValueError('Incomplete attachment chunk')
                    if self.rfile.readline(3) != b'\r\n':
                        raise ValueError('Incomplete final attachment chunk')
                else:
                    body.extend(self.rfile.read(int(self.headers.get('content-length', 0))))
                if self.command == 'PUT':
                    expected, path, credential, reply = png, route, upload, b'{}'
                elif self.command == 'GET':
                    expected, path, credential, reply = b'', route + '/preview', preview, png
                else:
                    expected, path, credential, reply = b'{}', '/v1/chat/completions', None, b'{}'
                packets.append((self.command, self.path == path, body == expected,
                                self.headers.get('X-Q4T-Client-Id') == 'alpha',
                                self.headers.get('X-Q4T-Gateway-Token') == self.server.binding,
                                credential is None or self.headers.get('Authorization') ==
                                f'Q4T-ChatKit {issuer} Bearer {credential}'))
                self.send_response(200)
                self.send_header('x-request-id', self.headers.get('x-request-id') or 'req-' + secrets.token_hex(16))
                self.send_header('content-type', 'image/png' if self.command == 'GET' else 'application/json')
                self.send_header('content-length', str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

            do_GET = do_PUT = do_POST = answer

        with tempfile.TemporaryDirectory(dir=output) as tmp:
            root = Path(tmp).resolve()
            tls = certificate(root/'tls')
            verify = ssl.create_default_context(cafile=tls['certificate'])
            state = Path(binding.chatkit_environment(root, str(uuid.uuid4()))[SIGNER])
            with os.fdopen(os.open(state, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as private:
                private.write(signing_key)
            with server.ThreadingHTTPServer(('127.0.0.1', 0), Peer) as upstream:
                worker = threading.Thread(target=upstream.serve_forever, kwargs={'poll_interval': .05})
                worker.start()
                port = unused_operations_port(0, upstream.server_port)
                traces = set()
                rotated = secrets.token_hex(32)
                try:
                    for i, (key, status) in enumerate(((client_key, 200), (client_key, 200), (rotated, 401))):
                        upstream.binding = secrets.token_hex(32)
                        with self.subTest(generation=i), mock.patch.dict(os.environ, {SIGNER: str(state)}):
                            gateway = NativeIngress(root/str(i), binary, port, upstream.server_port, None,
                                                    upstream.binding, {'alpha': key}, tls, lambda: True)
                            try:
                                seq = [('PUT', route, png, {'Authorization':'Bearer '+upload, 'Content-Type':'image/png'}, status),
                                       ('GET', public_preview, None, {}, status),
                                       ('POST', '/v1/chat/completions', b'{}', {'Authorization':'Bearer '+key,
                                                                              'Content-Type':'application/json'}, 200)]
                                for verb, path, body, headers, wanted in seq:
                                    conn = client.HTTPSConnection('127.0.0.1', port, context=verify, timeout=5)
                                    try:
                                        conn.request(verb, path, body, headers)
                                        reply = conn.getresponse()
                                        content = reply.read()
                                        self.assertEqual(reply.status, wanted, verb)
                                        trace = reply.getheader('x-request-id')
                                        self.assertTrue(trace and trace not in traces)
                                        traces.add(trace)
                                        if verb == 'GET' and wanted == 200:
                                            self.assertEqual(reply.getheader('content-type'), 'image/png')
                                            self.assertEqual(content, png)
                                    finally:
                                        conn.close()
                            finally:
                                gateway.close()
                finally:
                    upstream.shutdown()
                    worker.join(5)
                expected = ['PUT', 'GET', 'POST', 'PUT', 'GET', 'POST', 'POST']
                self.assertEqual(packets, [(verb, True, True, True, True, True) for verb in expected])
                self.assertEqual(len(traces), 9)
