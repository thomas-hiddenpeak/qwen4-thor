"""Two private file-store processes in succession. Never starts a model."""
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope.gpu_exclusive import common_lock
from tools.serve_audit.creation_recovery_matrix import EVIDENCE, bound_record, sdk_index
from tools.serve_audit.refresh_release_handoff import verify_registration
from tools.serve_recovery.child import verify_lease


def load(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def protected(build):
    pub = load(EVIDENCE / 'serve-combined-delivery-20261217/issued.json')['publication']
    verify_registration(build, pub, stopped_handoff=True)
    state = build / 'service-native-state'
    db = load(state / 'ledger.json')['state']
    assert db['desired'] == 'STOPPED' and not any(db['active'].values())
    records = {p: digest(p) for p in state.rglob('*') if p.is_file() and
               (p == state / 'ledger.json' or p.relative_to(state).parts[0].startswith(
                   ('client-', 'outer-recovery')))}
    assert len(records) == pub['protected_files'] == 13
    return records


def run_client(server, sdk, cfg, out, phase):
    tag = cfg['tag']
    cmd = ([sdk, '-IB', HERE / 'python_client.py'] if tag.startswith('python') else
           ['node', HERE / 'node_client.mjs', sdk])
    before = len(server.admissions)
    result = subprocess.run(cmd, input=json.dumps(cfg).encode(), capture_output=True, timeout=25)
    (out / (phase + '-' + tag + '.log')).write_bytes(result.stderr + result.stdout)
    result.check_returncode()
    row = json.loads(result.stdout)
    # HTTP requests and admission checks have different cardinalities.
    # Check at entry and connection, plus finalization of a streamed part.
    row['lanes'] = [r['lane'] for r in server.admissions[before:]]
    expected = ['data'] * 5 + ([] if cfg['prior'] else ['control'] * 2 + ['data'] * 2)
    assert row['tag'] == tag and len(row['events']) == (2 if cfg['prior'] else 4)
    assert row['lanes'] == expected, row['lanes']
    return row


def main(build, out):
    assert __debug__ and out.parent == ROOT / '.q4t-work' / HERE.name
    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_lease(fd, common_lock())
    before = protected(build)
    out.mkdir(mode=0o700)
    w = out.parent
    pins = bound_record(EVIDENCE, 'serve-file-recovery-20261217', 'build.json.gz')
    host, ingress = w / 'host', w / 'ingress'
    assert digest(host) == pins['links']['host']['binary']
    assert digest(ingress) == pins['ingress']['binary']
    sdks = load(w / 'sdk-paths.json')
    assert sorted(sdks) == sdk_index(EVIDENCE)
    os.environ.update(Q4T_FILES_HOST=str(host), Q4T_FILES_INGRESS=str(ingress),
                      Q4T_TEST_OUTPUT_DIR=str(out), PYTHONDONTWRITEBYTECODE='1')
    from tools.serve_responses.test_files_transport import Stack, certificates
    certs = out / 'certs'
    certificates(certs)
    os.environ['NODE_EXTRA_CA_CERTS'] = ca = str(certs / 'ca.pem')
    spec = dict(filename='cancel.txt', purpose='user_data', mime_type='text/plain', bytes=3)
    data = dict(backend=digest(host), ingress=digest(ingress), spec=spec, model_starts=0)
    source = None
    for phase in ('first', 'reopened'):
        stack = Stack(out / phase, certs, native=True, tls=True, prefix='/receipt',
                      json_limit=65536, history_objects=source)
        try:
            stage = data[phase] = dict(clients={}, pid=stack.backend.pid, entry=stack.entry.pid)
            for tag, sdk in sdks.items():
                prior = data['first']['clients'][tag]['id'] if source else None
                cfg = dict(url=f'https://127.0.0.1:{stack.port}/receipt/v1', owner=stack.key,
                           tag=tag, ca=ca, prior=prior, spec=spec)
                stage['clients'][tag] = run_client(stack, sdk, cfg, out, phase)
            if source:
                checks = stage['denied'] = []
                for foreign, key in ((True, 'python-3.55.1-create'), (False, 'absent')):
                    headers = {'Idempotency-Key': key, 'Content-Type': 'application/json'}
                    if foreign:
                        headers['Authorization'] = 'Bearer ' + stack.other_key
                    status, body = stack.request('POST', '/v1/uploads?q4t_replay_only=true',
                                                 json.dumps(spec).encode(), headers)
                    checks.append(dict(foreign=foreign, key=key, status=status, reply=json.loads(body)))
            status, body = stack.request('GET', '/v1/files')
            assert status == 200
            stage['files'] = json.loads(body)
            assert stack.error is None
        finally:
            stack.close()
        stage.update(backend_exit=stack.backend.returncode, entry_exit=stack.entry.returncode,
                     peer_closed=not stack.thread.is_alive(), admissions=len(stack.admissions))
        assert stage['backend_exit'] == 0 and stage['entry_exit'] in (0, -15) and stage['peer_closed']
        ready = load(stack.directory / 'ready.json')
        for port in (stack.port, ready['port'], ready['operations']):
            with socket.socket() as sock:
                sock.settimeout(1)
                assert sock.connect_ex(('127.0.0.1', port)) != 0
        stage['ports_free'] = True
        source = stack.directory / 'objects'
        (out / 'trace.json').write_text(json.dumps(data))
        print(phase, 'closed', stage['admissions'], flush=True)
    verify_lease(fd, common_lock())
    data.update(protected=len(before), unchanged=protected(build) == before)
    assert data['unchanged']
    (out / 'result.json').write_text(json.dumps(data))


if __name__ == '__main__':
    main(*[Path(v).resolve() for v in sys.argv[1:]])
