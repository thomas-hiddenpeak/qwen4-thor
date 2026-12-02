"""Bind the local acceptance requests to the two sockets of the tested child."""
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import socket
import threading
import unittest

from tools.serve_cuda_quota_integration.private_pool_business import http, owned_listeners
from tools.serve_ops.contracts import InvalidObservation
from tools.serve_service.package import sha


class ListenerTests(unittest.TestCase):
    def test_readiness_get_and_chat_post_use_a_real_loopback_connection(self):
        received = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                received.append((self.command, self.path))
                self.send_response(503)
                self.end_headers()

            def do_POST(self):
                body = self.rfile.read(int(self.headers['Content-Length']))
                received.append((self.command, self.path, self.headers['Content-Type'], json.loads(body)))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'data: [DONE]\n\n')

            def log_message(self, *args):
                pass

        with HTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .02}, daemon=True)
            thread.start()
            try:
                port = server.server_port
                self.assertEqual(http(port, '/readyz'), (503, b''))
                body = {'stream': True, 'messages': [{'role': 'user', 'content': '你好'}]}
                self.assertEqual(http(port, '/v1/chat/completions', body=body), (200, b'data: [DONE]\n\n'))
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(received, [('GET', '/readyz'), ('POST', '/v1/chat/completions', 'application/json', body)])

    def test_distinct_owned_loopback_listeners_and_binary(self):
        with ExitStack() as stack:
            sockets = [stack.enter_context(socket.socket()) for _ in range(2)]
            for sock in sockets:
                sock.bind(('127.0.0.1', 0))
                sock.listen()
            public, operations = [sock.getsockname()[1] for sock in sockets]
            pid, digest = os.getpid(), sha(Path('/proc/self/exe'))
            row = owned_listeners(pid, public, operations, digest)
            self.assertNotEqual(row['public_inode'], row['operations_inode'])
            self.assertEqual(row['executable_sha256'], digest)
            with self.assertRaises(InvalidObservation):
                owned_listeners(pid, public, public, digest)
            with self.assertRaises(InvalidObservation):
                owned_listeners(os.getppid(), public, operations, digest)
            with self.assertRaisesRegex(RuntimeError, 'candidate'):
                owned_listeners(pid, public, operations, '0'*64)
