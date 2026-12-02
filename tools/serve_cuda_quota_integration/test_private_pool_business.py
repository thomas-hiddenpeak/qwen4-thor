"""Bind the local acceptance requests to the two sockets of the tested child."""
from contextlib import ExitStack
import os
from pathlib import Path
import socket
import unittest

from tools.serve_cuda_quota_integration.private_pool_business import owned_listeners
from tools.serve_ops.contracts import InvalidObservation
from tools.serve_service.package import sha


class ListenerTests(unittest.TestCase):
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
