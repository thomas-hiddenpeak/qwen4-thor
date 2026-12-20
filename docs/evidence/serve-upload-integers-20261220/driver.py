"""Upload byte and expiry validation through the native file store and TLS."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(HERE)]
from tools.evalscope.gpu_exclusive import common_lock
from tools.serve_audit.refresh_release_handoff import verify_registration
from tools.serve_recovery.child import verify_lease
from vectors import body, vectors


def load(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def protected(build):
    pub = load(HERE.parent / 'serve-combined-delivery-20261217/issued.json')['publication']
    verify_registration(build, pub, stopped_handoff=True)
    state = build / 'service-native-state'
    db = load(state / 'ledger.json')['state']
    assert db['desired'] == 'STOPPED' and not any(db['active'].values())
    records = {p: digest(p) for p in state.rglob('*') if p.is_file() and
               (p == state / 'ledger.json' or p.relative_to(state).parts[0].startswith(
                   ('client-', 'outer-recovery')))}
    assert len(records) == pub['protected_files'] == 13
    return records


def exercise(phase, request, saved):
    """Drive a live backend or recheck the recorded messages without network."""
    rows = list(vectors())
    good = body('3', '3600')

    def post(label, key, raw, expected=200, lookup=False, other=False):
        if lookup:
            raw = raw[:-1] + ',"q4t_replay_only":true}'
        return request(label, 'POST', '/v1/uploads', expected, raw, key, other)

    for i in (0, 4):
        key = f'legacy-{i}'
        raw = rows[i][0]
        if phase == 'original':
            value = post(key, key, raw)
            assert value['status'] == 'pending' and value['bytes'] == 3
            saved[key] = value
        else:
            assert post(key, key, raw, lookup=True) == saved[key]
            assert post('retry-' + key, key, raw) == saved[key]
            error = post('changed-' + key, key, good, 409)['error']
            assert error['code'] == 'idempotency_key_conflict'
    if phase == 'original':
        return
    if phase == 'candidate':
        for i, (raw, reason) in enumerate(rows[:8]):
            key = f'bad-{i}'
            error = post(key, key, raw, 400)['error']
            assert error['code'] == 'invalid_request' and error['param'] == reason.split()[-1]
            missed = post('missing-' + key, key, raw, 409, lookup=True)
            assert missed['error']['code'] == 'stored_write_outcome_unknown'
        for i in (1, 5):
            raw, reason = rows[i]
            error = post(f'unkeyed-{i}', '', raw, 400)['error']
            assert error['code'] == 'invalid_request' and error['param'] == reason.split()[-1]
        for i in (0, 4):
            value = post(f'fixed-{i}', f'bad-{i}', body('3.0', '3.6e3'))
            assert value['id'].startswith('upload_') and value['bytes'] == 3
            assert value['status'] == 'pending'
            assert post(f'equal-{i}', f'bad-{i}', good, lookup=True) == value
            saved[f'fixed-{i}'] = value
        assert len({v['id'] for v in saved.values()}) == 4
        path = '/v1/uploads/' + saved['fixed-0']['id']
        wire = ('--p\r\nContent-Disposition: form-data; name="data"; filename="part.bin"\r\n'
                'Content-Type: application/octet-stream\r\n\r\nabc\r\n--p--\r\n')
        part = request('part', 'POST', path + '/parts', 200, wire, 'part', False,
                       'multipart/form-data; boundary=p')
        assert part['id'].startswith('part_')
        spec = json.dumps({'part_ids': [part['id']]})
        done = request('complete', 'POST', path + '/complete', 200, spec)
        assert done['id'] == saved['fixed-0']['id'] and done['status'] == 'completed'
        file = done['file']
        assert file['bytes'] == 3 and file['expires_at'] - file['created_at'] == 3600
        saved['done'] = done
    else:
        assert post('receipt', 'bad-0', good, lookup=True) == saved['done']
        assert post('pending', 'bad-4', good, lookup=True) == saved['fixed-4']
        miss = post('foreign', 'bad-4', good, 409, lookup=True, other=True)
        assert miss['error']['code'] == 'stored_write_outcome_unknown'
    path = '/v1/files/' + saved['done']['file']['id']
    assert request('content', 'GET', path + '/content', 200) == 'abc'


def transact(stack, events):
    def request(label, method, path, expected, raw=None, key='', other=False,
                media='application/json'):
        headers = {'Content-Type': media} if raw is not None else {}
        if key:
            headers['Idempotency-Key'] = key
        if other:
            headers['Authorization'] = 'Bearer ' + stack.other_key
        status, data = stack.request(method, path, raw.encode() if raw else None, headers)
        value = data.decode() if path.endswith('/content') and status == 200 else json.loads(data)
        events.append([label, method, path, raw, key, other, media, status, value])
        assert status == expected, (label, status, value)
        return value
    return request


def main(build, out):
    w = ROOT / 'build' / HERE.name
    assert __debug__ and out.parent == w and out.name.startswith('run-')
    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_lease(fd, common_lock())
    before = protected(build)
    out.mkdir(mode=0o700)
    ingress = w.parent / 'serve-compact-parent-20261220/q4t-ingress'
    assert digest(ingress) == load(HERE.parent / 'serve-batch-files-20261220/ingress.json')['binary']
    for name in ('original', 'host', 'units'):
        assert digest(w / name) == load(w / f'{name}-link.json')['binary']
    os.environ.update(Q4T_FILES_INGRESS=str(ingress), Q4T_TEST_OUTPUT_DIR=str(out),
                      PYTHONDONTWRITEBYTECODE='1')
    from tools.serve_responses import test_files_transport as transport
    with (out / 'units.log').open('xb') as log:
        result = subprocess.run([w / 'units', '--required-list', HERE / 'required.txt'],
                                stdout=log, stderr=subprocess.STDOUT, timeout=90)
    data = dict(ingress=digest(ingress), units=digest(w / 'units'),
                test_exit=result.returncode, model_starts=0, phases={})
    certs = out / 'certs'
    transport.certificates(certs)
    source, saved = None, {}
    for phase in ('original', 'candidate', 'reopened'):
        transport.HOST = w / ('original' if phase == 'original' else 'host')
        stack = transport.Stack(out / phase, certs, native=True, tls=True,
                                prefix='/receipt', json_limit=65536, history_objects=source)
        stage = data['phases'][phase] = dict(backend=digest(transport.HOST), events=[])
        try:
            exercise(phase, transact(stack, stage['events']), saved)
            assert stack.error is None
        finally:
            stack.close()
            (out / 'trace.json').write_text(json.dumps(data))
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
        for filename in ('ingress.json', 'policy.json'):
            (stack.directory / filename).unlink()
        print(phase, len(stage['events']), 'business requests, closed', flush=True)
    shutil.rmtree(certs)
    verify_lease(fd, common_lock())
    data.update(protected=len(before), unchanged=protected(build) == before)
    assert data['unchanged']
    (out / 'result.json').write_text(json.dumps(data, indent=2) + '\n')
    result.check_returncode()


if __name__ == '__main__':
    main(*[Path(v).resolve() for v in sys.argv[1:]])
