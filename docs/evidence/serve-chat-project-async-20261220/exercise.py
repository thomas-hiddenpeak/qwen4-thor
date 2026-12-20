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

from tools.examples import response_project_receipt as app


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
    record['receipt'] = data['application_state']['stored_chat_creation_receipt']
    sources = ('tools/examples/response_project_receipt.py',
               'tools/examples/js/response_project_receipt.mjs',
               'tools/examples/js/response_project_store.py')
    record['sources'] = {p: hashlib.sha256((root/p).read_bytes()).hexdigest() for p in sources}
    path = 'docs/evidence/serve-combined-delivery-20261217/issued.json'
    sha = hashlib.sha256((root/path).read_bytes()).hexdigest()
    assert sha == '43ffb1a8d8b2a676c0b748c66f5c32d1151c69648b2698624019afe80527ba83'
    config = dict(tenant='alpha', model=model, record=path, sha256=sha)
    budget = 10  # Chat POST budget, separate from one capabilities GET

    def observe(label):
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
            if not (row['owned'] or row['alpha']['reserved']):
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

    def run(structured, action, sdk):
        nonlocal budget
        operation = out/('typed' if structured else 'ordinary')
        allowance = dict(cut=1, drop=2, resume=1, local=0)[action]
        assert budget >= allowance
        language, version = sdk.split('-')
        cfg = dict(settings=dict(config, structured=structured), url=url, ca=str(ca),
                   token=keys['alpha'], action=action, path=str(operation),
                   caps=None if action == 'local' else data, allowance=allowance,
                   version=version, sdk=sdks[sdk])
        cmd = ([sdks[sdk], '-IB', stage/'action.py'] if language == 'python'
               else ['node', stage/'action.mjs'])
        env = dict(os.environ, NODE_EXTRA_CA_CERTS=ca)
        with subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as proc:
            try:
                raw, errors = proc.communicate(json.dumps(cfg), timeout=90)
            except BaseException:
                proc.kill()
                proc.communicate()
                raise
        assert len(raw) < 1 << 20 and not any(k in raw for k in keys.values())
        rows = [json.loads(line) for line in raw.splitlines()]
        received = [row for row in rows if 'key' in row]
        changes = opened()
        record['actions'].append(dict(name=action, typed=structured, sdk=sdk, pid=proc.pid, reads=changes,
                                      gateway=record['gateways'][-1], code=proc.returncode, rows=rows))
        print(operation.name, action, sdk, proc.returncode, changes, len(received), flush=True)
        if proc.returncode:
            if not any(k in errors for k in keys.values()):
                (out/'child-error.log').write_text(errors)
            raise RuntimeError('Chat client failed: '+action)
        assert len(received) == allowance
        budget -= len(received)
        assert changes == (['open', 'close'] if action == 'drop' else [])
        if action == 'cut':
            assert not (operation/'claim').exists()
            prefix = app._ChatEvents(operation, app._load(operation/'intent')).read()
            assert prefix and b'[DONE]' not in prefix and b'chatcmpl-auto-' in prefix
            rows[-1]['prefix'] = prefix.decode()
        if action == 'drop':
            assert (operation/'result').exists() and not (operation/'answer-tip').exists()
        assert (operation/'final').exists() == (action in ('resume', 'local'))
        observe(operation.name+'-'+action)
        return rows[-1]

    try:
        observe('start')
        for typed, submit, tool in ((False, 'python-2.8.1', 'node-6.34.0'),
                                    (True, 'node-7.47.0', 'python-2.33.0')):
            assert run(typed, 'cut', submit)['interruption'] == 'cut'
            assert run(typed, 'drop', tool)['interruption'] == 'drop'
        bind()
        for typed, sdk, other in ((False, 'python-3.42.1', 'node-7.47.0'),
                                  (True, 'node-6.34.0', 'python-3.55.1')):
            proof = run(typed, 'resume', sdk)['proof']
            assert proof['publication_revision'] == 794 and proof['sha256'] == sha
            assert run(typed, 'local', other)['proof'] == proof
            operation = out/('typed' if typed else 'ordinary')
            original = app.chat_client.ChatClient(url, api_key=keys['alpha'], ca_file=ca)
            original.opener = None  # No network allowed on local re-open.
            old = app.ChatReleaseLookup(operation, original, structured=typed, **config)
            assert old.resume(capabilities=None) == proof and opened() == []
            record['actions'][-1]['sync'] = proof
    finally:
        os.close(notify)
    for item in record['observations']:
        assert not any(item['beta'].values())
    end = record['observations'][-1]
    assert end['alpha']['admitted'] == 4 and end['alpha']['reserved'] == 0
    assert end['alpha']['tokens'] == end['prompt'] + end['generated']
    record['chat_requests'] = 10-budget
    assert all(hashlib.sha256((root/p).read_bytes()).hexdigest() == record['sources'][p] for p in sources)
    print('confirmed two queries, tokens', end['alpha']['tokens'], flush=True)
