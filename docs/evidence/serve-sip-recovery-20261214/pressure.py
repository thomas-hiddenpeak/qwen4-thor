import contextlib
from pathlib import Path
import socket
import subprocess
import sys
import unittest
stage = Path(__file__).resolve().parent
sys.path.insert(0, str(stage.parents[1]))
from tools.serve_live.test_sip_trunk import TrunkFixture, PEER, SCOPE
from tools.serve_service.package import save

class Test(TrunkFixture, unittest.TestCase):
    pass

Test.setUpClass()
try:
    with contextlib.ExitStack() as group:
        sockets = [group.enter_context(socket.socket()) for _ in range(2)]
        for sock in sockets:
            sock.bind(('127.0.0.1', 0))
        rows = [dict(client_id=SCOPE, listen_ip='127.0.0.1', port=sock.getsockname()[1],
                     certificate_dir=str(Test.pki), peer_subject=PEER) for sock in sockets]
    test_file = Test.root/'fixture.json'
    save(test_file, dict(trunks=rows))
    subprocess.run(['sudo','-n','/usr/bin/python3','-IB', stage/'kernel.py',
                    sys.argv[1], test_file], check=True)
finally:
    Test.doClassCleanups()
