"""One manual Thor business check. Run only inside gpu_exclusive.py."""
import contextlib
import http.client
import json
import os
from pathlib import Path
import re
import signal
import socket
import sys
import time
from types import SimpleNamespace

if not __debug__:
    raise SystemExit('Assertions required before starting this fixture')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contract import ROOT, Session, role, until, usage_policy


def exchange(case, key, expected, chat=False):
    connection = http.client.HTTPConnection('127.0.0.1', case.c.ports[0], timeout=60)
    try:
        headers = {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'}
        if chat:
            body = dict(model='qwen3.8-flash-next', temperature=0, reasoning_effort='none',
                        max_tokens=32, store=False, messages=[dict(role='user', content=
                        'What is 19 + 23? Return only the number.')])
            connection.request('POST', role.CHAT, json.dumps(body), headers)
        else:
            connection.request('GET', '/v1/models', headers=headers)
        response = connection.getresponse()
        assert response.status == expected, ('unexpected gateway status', response.status, expected)
        body = response.read(1048576)
        if chat:
            result = json.loads(body)
            choice, usage = result['choices'][0], result['usage']
            assert choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == '42'
            assert usage['total_tokens'] == usage['prompt_tokens'] + usage['completion_tokens']
            return dict(http=200, text='42', finish='stop', tokens=usage['total_tokens'])
        return expected
    finally:
        connection.close()


def exercise(driver, binaries, work, gpu):
    start = time.monotonic()
    proof = dict(model_starts=1, real_engine=True, real_ingress=True, synthetic_guardian=True,
                 real_grant=False, private_state=True, registration_changed=False,
                 programs={p.name: role.sha(p.read_bytes()) for p in
                           [driver, *(binaries / x for x in ('q4t', 'q4t-guardian', 'q4t-ingress'))]})
    with contextlib.ExitStack() as cleanup:
        s = Session(driver, binaries, work, cleanup, 'business', gpu=gpu)
        c = s.c
        print('private model started', flush=True)
        c.listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        c.listener.bind(f'\0q4t-{os.geteuid()}-{c.id}')
        c.listener.listen(16)
        cleanup.callback(c.listener.close)
        cleanup.callback(c.stop)
        c.row = dict(state='STARTING', model_generation=1, model_ready=False,
                     model_admission_open=False, stop_requested=False, business_ready=False,
                     quota_wait_ms=0, gateway_bound_model=0)
        c.start()
        proof['starting'] = exchange(s, role.ALPHA, 503)

        def loaded():
            assert not s.step()['failed']
            conn = http.client.HTTPConnection('127.0.0.1', c.ports[2], timeout=2)
            try:
                conn.request('GET', '/readyz')
                response = conn.getresponse()
                return response.status == 200 and json.loads(response.read())['ready']
            except (OSError, http.client.HTTPException):
                return False
            finally:
                conn.close()

        until(loaded, seconds=300, interval=.25)
        print('model ready, checking binding', flush=True)
        assert s.begin(delay=2)
        assert not s.begin()

        def wait_for(key):
            result = s.step()
            assert not result['failed'], 'self-check failed'
            return result if result[key] else None

        checked = until(lambda: wait_for('checked'), seconds=33, interval=.005)
        assert not checked['ready'] and not checked['refusal']
        proof['check'] = dict(post=1, strict_json=True, prompt=checked['prompt'],
                              completion=checked['completion'], duplicate_denied=True)
        print('strict schema self-check completed', flush=True)
        proof['restoring'] = exchange(s, role.BETA, 503)
        ready = until(lambda: wait_for('ready'), seconds=20)
        s.verify(ready)
        identity = ready['proof']
        c.model = SimpleNamespace(row=identity)
        c.row = dict(c.row, model_owner=s.owner, model_pid=s.owner['pid'],
                     model_start_ticks=s.owner['start_ticks'], binding=identity['binding'],
                     model_ready=True, model_admission_open=True, state='READY')
        c.bound()
        print('gateway bound after usage recovery', flush=True)
        proof['invalid_key'] = exchange(s, role.NEW, 401)
        proof['chats'] = []
        for key in (role.ALPHA, role.BETA):
            proof['chats'].append(exchange(s, key, 200, chat=True))
            assert s.step()['proof'] == identity
        assert role.supervisor.process_identity(s.owner['pid']) == s.owner
        proof['same_process'] = True
        for pid in (s.owner['pid'], s.proc.pid, c.proc.pid, role.ingress_pid(c)):
            assert b'libpython' not in Path(f'/proc/{pid}/maps').read_bytes()
        proof['no_libpython_observed'] = True
        c.row.update(model_admission_open=False, model_ready=False, business_ready=False)
        proof['closing'] = exchange(s, role.ALPHA, 503)
        assert s.call(op='freeze')
        sealed = until(lambda: wait_for('sealed'), seconds=12)
        assert not sealed['ready']
        journal = json.loads((c.root / 'client-usage/policy.json').read_bytes())['state']['policy']
        usage_policy.validate(journal)
        assert journal['phase'] == 'sealed' and journal['generation'] == 1
        assert journal['owner'] == s.owner
        actual = journal['snapshot']['clients']
        assert [x['id'] for x in actual] == ['alpha', 'beta']
        for row, chat in zip(actual, proof['chats'], strict=True):
            assert row['admitted'] == row['requests'] == '1'
            assert int(row['settled_tokens']) == int(row['tokens']) == chat['tokens']
        proof['sealed'] = dict(generation=1, customers=2, requests=2, tokens_matched=True,
                               bootstrap_replaced=True)
        s.detach()
        print('sealed both client accounts, retiring', flush=True)
    assert not Path(f"/proc/{s.owner['pid']}").exists()
    proof['reaped'] = True
    proof['elapsed_seconds'] = round(time.monotonic() - start, 3)
    return proof


def main(driver, binaries, work, header, model):
    assert os.geteuid() != 0
    os.umask(0o077)
    lease_fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    lease = ROOT / '.q4t-work/gpu-exclusive.lock'
    assert os.path.samefile(f'/proc/self/fd/{lease_fd}', lease)
    protocol = re.search(r'kProtocol\[\] = "([0-9a-f]{64})"', header.read_text())[1]
    gpu = dict(lease_fd=lease_fd, lease=str(lease), model=str(model), protocol=protocol)
    work.mkdir(mode=0o700)

    def stop(*_):
        raise InterruptedError('stage interrupted')

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(600)
    result = exercise(driver, binaries, work, gpu)
    signal.alarm(0)
    (work / 'business.json').write_text(json.dumps(result, indent=2) + '\n')
    print('PASS generation self-check, admission, two clients and sealed usage')


if __name__ == '__main__':
    main(*(Path(x).resolve() for x in sys.argv[1:]))
