"""Run the v2 handoff on a pinned native Files fixture inside one project lease."""
import base64
from functools import partial
import gzip
from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import secrets
import socket
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope.gpu_exclusive import common_lock
from tools.serve_audit import file_receipt_handoff as handoff
from tools.serve_audit.creation_recovery_matrix import EVIDENCE, bound_record
from tools.serve_audit.refresh_release_handoff import verify_registration
from tools.serve_recovery.child import verify_lease

SOURCE = 'serve-file-recovery-20261217'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def protected(build):
    pub = json.loads((EVIDENCE/'serve-combined-delivery-20261217/issued.json').read_bytes())['publication']
    verify_registration(build, pub, stopped_handoff=True)
    state = build/'service-native-state'
    ledger = json.loads((state/'ledger.json').read_bytes())['state']
    assert ledger['desired'] == 'STOPPED' and not any(ledger['active'].values())
    pins = {p:digest(p) for p in state.rglob('*') if p.is_file() and
            (p == state/'ledger.json' or p.relative_to(state).parts[0].startswith(('client-', 'outer-recovery')))}
    assert len(pins) == pub['protected_files'] == 13
    return pins


def run(build, binaries, out):
    assert __debug__ and out.parent == ROOT/'.q4t-work'/HERE.name
    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_lease(fd, common_lock())
    before = protected(build)
    pins = bound_record(EVIDENCE, SOURCE, 'build.json.gz')
    host, ingress = binaries/'host', binaries/'ingress'
    assert digest(host) == pins['links']['host']['binary']
    assert digest(ingress) == pins['ingress']['binary']
    source = bound_record(EVIDENCE, SOURCE, 'observation.json.gz')
    caps = json.loads(base64.b64decode(source['base64']['capabilities.wire']))
    out.mkdir(mode=0o700)
    os.environ.update(Q4T_FILES_HOST=str(host), Q4T_FILES_INGRESS=str(ingress),
                      Q4T_TEST_OUTPUT_DIR=str(out), PYTHONDONTWRITEBYTECODE='1')
    from tools.serve_responses.test_files_transport import Stack, certificates
    cert = out/'certs'
    certificates(cert)
    run_id = secrets.token_hex(16)
    (out/'run-id').write_text(run_id)
    stages, stores = [], []
    previous = None
    for index, budget in enumerate((6, 21, 19)):
        folder = out/str(index)
        server = Stack(folder, cert, native=True, tls=True, prefix='/receipt',
                       json_limit=65536, history_objects=previous)
        calls = []
        try:
            def send(tenant, method, path, headers, body, *, discard=False):
                assert len(calls) < budget and server.tls and server.context.check_hostname
                assert not server.error and path.endswith('/cancel') == discard
                key = {'alpha': server.key, 'beta': server.other_key}[tenant]
                conn = HTTPSConnection('127.0.0.1', server.port, context=server.context, timeout=5)
                try:
                    conn.request(method, server.prefix + path, body, dict(headers, Authorization='Bearer '+key))
                    with conn.getresponse() as response:
                        raw = None if discard else response.read(65537)
                        calls.append([method, path, response.status, discard])
                        (folder/'calls.json').write_text(json.dumps(calls))
                        return response.status, response.getheader('X-Should-Retry'), raw
                finally:
                    conn.close()

            stages.append(handoff.exercise(run_id, stages, caps, send, cancel=partial(send, discard=True)))
            assert not server.error and len(calls) == budget
        finally:
            server.close()
        assert not server.thread.is_alive() and server.backend.poll() == 0 and server.entry.poll() in (0,-15)
        ready = json.loads((folder/'ready.json').read_bytes())
        for port in (server.port, ready['port'], ready['operations']):
            with socket.socket() as sock:
                sock.settimeout(1)
                assert sock.connect_ex(('127.0.0.1',port)) != 0
        previous = folder/'objects'
        records = [json.loads(p.read_bytes())['record'] for p in previous.glob('*.json')
                   if not p.name.startswith('.')]
        stores.append(dict(backend_pid=server.backend.pid, ingress_pid=server.entry.pid,
                           backend_exit=server.backend.returncode, ingress_exit=server.entry.returncode,
                           ports_free=True, peer_closed=True, requests=calls,
                           receipts=sum(r['id'].startswith('storedkey_') for r in records),
                           files=sorted(r['id'] for r in records if r['id'].startswith('file_')),
                           uploads={r['id']:r['data']['upload']['status'] for r in records
                                    if r['id'].startswith('upload_')}))
        (out/'progress.json').write_text(json.dumps(dict(stages=stages, stores=stores)))
        print(index, len(calls), stores[-1]['receipts'], len(stores[-1]['files']), flush=True)
    handoff.review(stages)
    verify_lease(fd, common_lock())
    assert protected(build) == before
    result = dict(stages=stages, stores=stores, binaries=dict(host=digest(host), ingress=digest(ingress)),
                  source_capabilities=SOURCE, protected=len(before), unchanged=True,
                  model_starts=0, distinct_packages=0)
    (out/'observations.json.gz').write_bytes(gzip.compress(json.dumps(result).encode(), mtime=0))


if __name__ == '__main__':
    run(*[Path(arg).resolve() for arg in sys.argv[1:]])
