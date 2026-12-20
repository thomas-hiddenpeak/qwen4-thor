"""Real release query with a fresh process for each explicit resume."""
from contextlib import closing
import ctypes
import os
import struct
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import ssl
import subprocess
import time


def project(record, keys, model, front, get, bind, tls, sdks, out):
    stage = Path(__file__).resolve().parent
    root = stage.parents[1]
    url = f'https://127.0.0.1:{front}/v1'
    ca = tls['certificate']
    with closing(HTTPSConnection('127.0.0.1', front, context=ssl.create_default_context(cafile=ca),
                                 timeout=8)) as client:
        client.request('GET', '/v1/capabilities', headers={'Authorization': 'Bearer ' + keys['alpha']})
        response = client.getresponse()
        assert response.status == 200
        data = json.loads(response.read())
    record['receipt'] = data['responses']['creation_receipt']
    caps = dict(responses=dict(creation_receipt=record['receipt']))
    path = 'docs/evidence/serve-combined-delivery-20261217/issued.json'
    sha = hashlib.sha256((root/path).read_bytes()).hexdigest()
    assert sha == '43ffb1a8d8b2a676c0b748c66f5c32d1151c69648b2698624019afe80527ba83'
    config = dict(structured=True, tenant='alpha', model=model, record=path, sha256=sha)
    budget = 19  # the capability GET used one of twenty calls

    def observe(record, label, idle=True):
        for _ in range(160):
            status, buf = get('/metrics')
            assert status == 200
            values = dict(line.rsplit(' ', 1) for line in buf.decode().splitlines()
                          if line.startswith('q4t_'))
            status, raw = get('/v1/config')
            assert status == 200
            jobs = json.loads(raw)['responses_background']
            row = dict(label=label, owned=jobs['owned'], running=jobs['running'],
                       prompt=int(values['q4t_prompt_tokens_total']),
                       generated=int(values['q4t_generation_tokens_total']))
            for tenant in keys:
                def counter(metric):
                    return int(values[f'q4t_client_rate_{metric}{{client="{tenant}"}}'])
                row[tenant] = dict(admitted=counter('admitted_total'),
                                   tokens=counter('settled_tokens_total'),
                                   reserved=counter('reserved_tokens'))
            if not idle or not (row['owned'] or row['alpha']['reserved']):
                record['observations'].append(row)
                return
            time.sleep(.1)
        raise AssertionError(row)


    # Count opens followed by closes on the pinned inode, independently of
    # which SDK process owns the private operation and runs the read.
    libc = ctypes.CDLL(None, use_errno=True)
    notify = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    assert notify >= 0
    wd = libc.inotify_add_watch(notify, os.fsencode(root/path), 0x20 | 0x10)
    assert wd >= 0

    def opened():
        try:
            data = os.read(notify, 4096)
        except BlockingIOError:
            return []
        events = []
        for watcher, mask, cookie, length in struct.iter_unpack('iIII', data):
            assert watcher == wd and not cookie and not length
            events.append({0x20: 'open', 0x10: 'close'}[mask])
        return events

    def run(beta, action, sdk):
        nonlocal budget
        operation = out/('beta' if beta else 'ordinary')
        allowance = min(budget, dict(drop=1, cut=2, resume=1, local=0)[action])
        assert allowance > 0 or action == 'local'
        language, version = sdk.split('-')
        cfg = dict(settings=dict(config, beta=beta), url=url, ca=ca, token=keys['alpha'],
                   action=action, path=str(operation), caps=caps, allowance=allowance,
                   version=version, sdk=sdks[sdk])
        cmd = ([sdks[sdk], '-IB', stage/'action.py'] if language == 'python'
               else ['node', stage/'action.mjs'])
        env = dict(os.environ, NODE_EXTRA_CA_CERTS=ca)
        with subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as proc:
            try:
                raw, errors = proc.communicate(json.dumps(cfg), timeout=43)
            except BaseException:
                proc.kill()
                raise
        assert len(raw) < 1 << 20 and not any(k in raw for k in keys.values())
        rows = [json.loads(line) for line in raw.splitlines()]
        received = [row for row in rows if 'method' in row]
        changes = opened()
        record['actions'].append(dict(name=action, beta=beta, sdk=sdk, pid=proc.pid, reads=changes,
                                      gateway=record['gateways'][-1], code=proc.returncode, rows=rows))
        print(operation.name, action, sdk, proc.returncode, changes,
              [r['method'] for r in received], flush=True)
        if proc.returncode not in (0, 74):
            if not any(k in errors for k in keys.values()):
                (out/'child-error.log').write_text(errors)
            raise RuntimeError('project client failed: '+action)
        assert all(row['pid'] == proc.pid and row['sdk'] == sdk for row in rows)
        assert len(received) <= allowance
        budget -= len(received)
        return rows[-1]

    try:
        observe(record, 'start')
        for beta, submit, tool in ((False, 'python-2.8.1', 'node-6.34.0'),
                                   (True, 'node-7.47.0', 'python-2.33.0')):
            first = run(beta, 'drop', submit)
            assert first.get('dropped') or first.get('http') == 200
            observe(record, 'call')
            item = run(beta, 'cut', tool)
            if 'pending' in item:
                assert item['pending'] in ('queued', 'in_progress')
                observe(record, 'pending')
                item = run(beta, 'cut', tool)
            assert item['cut'].startswith('resp_')
            observe(record, 'answer')
        bind()
        for beta, sdk, other in ((False, 'python-3.42.1', 'node-6.34.0'),
                                 (True, 'node-7.47.0', 'python-3.55.1')):
            proof = run(beta, 'resume', sdk)['proof']
            assert proof['publication_revision'] == 794 and proof['sha256'] == sha
            assert run(beta, 'local', other)['proof'] == proof
            assert [change for a in record['actions'] if a['beta'] == beta
                    for change in a['reads']] == ['open', 'close']
        observe(record, 'end')
    finally:
        os.close(notify)
    for item in record['observations']:
        assert not any(item['beta'].values())
    end = record['observations'][-1]
    assert end['alpha']['admitted'] == 4 and end['alpha']['reserved'] == 0
    assert end['alpha']['tokens'] == end['prompt'] + end['generated']
    record['business_requests'] = 20-budget
    print('confirmed two queries, tokens', end['alpha']['tokens'], flush=True)
