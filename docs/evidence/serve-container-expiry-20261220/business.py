"""Private native TLS under the project lease. Reopen the closed store twice."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(HERE.parent / 'serve-upload-integers-20261220')]
from conditions import create as spec, ROUNDED, VALID, INVALID
from driver import common_lock, digest, load, protected, transact, verify_lease


def exercise(phase, request, saved):
    root = '/v1/containers'

    def create(label, token, status=200, file=None):
        return request(label, 'POST', root, status, spec(token, label, file))

    def check(label, item, minutes):
        assert item['name'] == label and item['status'] == 'running'
        assert item['expires_after'] == {'anchor': 'last_active_at', 'minutes': minutes}
        assert item['last_active_at'] >= item['created_at'] > 0
        assert item['id']
        if label in saved:
            old = saved[label]
            assert item['id'] == old['id'] and item['created_at'] == old['created_at']
            assert item['last_active_at'] > old['last_active_at']
        saved[label] = item

    if phase == 'original':
        check('legacy', create('legacy', ROUNDED[0]), 1)
        check('existing', create('existing', '2'), 2)
        return
    for label, minutes in [('legacy', 1), ('existing', 2)]:
        path = root + '/' + saved[label]['id']
        check(label, request('renew-' + label, 'GET', path, 200), minutes)
    if phase == 'candidate':
        for index, token in enumerate(ROUNDED + INVALID):
            bad = create(f'reject-{index}', token, 400)['error']
            assert (bad['code'], bad['param']) == ('invalid_request', 'expires_after.minutes')
            if token in INVALID[-4:]:
                assert bad['message'] == 'Maximum idle time in minutes is 43200'
            elif token in ROUNDED:
                assert bad['message'] == 'Expected positive whole minutes'
        for index, token in enumerate((ROUNDED[1], '43201', '9007199254740993')):
            bad = create(f'priority-{index}', token, 400, 'file_missing')['error']
            assert (bad['code'], bad['param']) == ('invalid_request', 'expires_after.minutes')
            if index:
                assert bad['message'] == 'Maximum idle time in minutes is 43200'
        missing = create('missing', '1', 404, 'file_missing')
        assert missing['error']['code'] == 'object_not_found'
        for i, (token, minutes) in enumerate(zip(VALID, (20, 1, 1, 25, 43200), strict=True)):
            label = f'valid-{i}'
            check(label, create(label, token), minutes)
    else:
        for i, minutes in enumerate((20, 1, 1, 25, 43200)):
            label = f'valid-{i}'
            path = root + '/' + saved[label]['id']
            check(label, request('renew-' + label, 'GET', path, 200), minutes)
        path = root + '/' + saved['legacy']['id']
        foreign = request('foreign', 'GET', path, 404, other=True)
        assert foreign['error']['code'] == 'object_not_found'
        assert request('delete', 'DELETE', path, 200)['deleted'] is True
        assert request('deleted', 'GET', path, 404)['error']['code'] == 'object_not_found'
        del saved['legacy']
    page = request('list', 'GET', root, 200)
    assert not page['has_more'] and len(page['data']) == len(saved)
    assert {item['id'] for item in page['data']} == {item['id'] for item in saved.values()}


def main(build, out):
    w = ROOT / 'build' / HERE.name
    assert __debug__ and out.parent == w and out.name.startswith('run-')
    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_lease(fd, common_lock())
    before = protected(build)
    out.mkdir(mode=0o700)
    prior = w.parent / 'serve-upload-integers-20261220'
    ingress = w / 'q4t-ingress'
    assert digest(prior / 'host') == load(HERE.parent / prior.name / 'host-link.json')['binary']
    assert digest(ingress) == load(HERE.parent / 'serve-batch-files-20261220/ingress.json')['binary']
    for name in ('host', 'units'):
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
        if source:
            # Cross the one-second activity timestamp before checking renewal.
            time.sleep(1.1)
        transport.HOST = (prior if phase == 'original' else w) / 'host'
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
