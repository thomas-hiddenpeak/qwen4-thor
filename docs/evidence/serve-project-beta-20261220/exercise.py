"""Real release query with a fresh process for each explicit resume."""
from contextlib import ExitStack, closing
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
    config = dict(tenant='alpha', model=model, record=path, sha256=sha)
    operation = out/'project'

    def observe(record, label, idle=True):
        for _ in range(90):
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


    def cleanup(proc):
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=5)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            stream.close()

    def prepare(stack, action, version):
        options = dict(config, beta=action != 'wrong-selector')
        cfg = dict(action=action, path=str(operation), url=url, token=keys['alpha'], ca=ca,
                   allowance=2, start=action == 'drop-call-create', config=options,
                   caps=None if action == 'local' else caps)
        cmd = [sdks['python-' + version], '-IB', stage/'action.py']
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        stack.callback(cleanup, proc)
        print(json.dumps(cfg), file=proc.stdin, flush=True)
        assert proc.stdout.readline() == 'ready\n', action
        return proc, action, version

    def execute(prepared):
        proc, action, version = prepared
        raw, errors = proc.communicate('go\n', timeout=48)
        assert len(raw) < 1 << 20 and all(k not in raw for k in keys.values())
        rows = [json.loads(line) for line in raw.splitlines()]
        record['actions'].append(dict(name=action, sdk=version, pid=proc.pid,
                                      gateway=record['gateways'][-1], code=proc.returncode, rows=rows))
        print(action, version, proc.returncode,
              [item['request'] for item in rows if 'request' in item], flush=True)
        if proc.returncode not in (0, 74):
            if not any(k in errors for k in keys.values()):
                (out/'child-error.log').write_text(errors)
            raise RuntimeError('project client failed: ' + action)
        assert proc.returncode == (74 if action in ('drop-call-create', 'cut-answer-id') else 0)
        assert all(row['pid'] == proc.pid and row['sdk'] == version for row in rows)
        return rows[-1]

    # Make the first lookup while the engine is still processing the task.
    # Start both clients ahead of time so library imports do not hide this window.
    observe(record, 'start')
    with ExitStack() as stack:
        submit = prepare(stack, 'drop-call-create', '2.8.1')
        recover = prepare(stack, 'recover', '3.55.1')
        assert execute(submit)['http'] == 200
        pending = execute(recover)
        assert pending['pending'] in ('queued', 'in_progress')
        assert not (operation/'claim').exists()
        observe(record, 'pending', idle=False)
        observe(record, 'call')
        assert execute(prepare(stack, 'wrong-selector', '2.33.0'))['wrong_selector']
        assert execute(prepare(stack, 'cut-answer-id', '2.33.0'))['saved'] == 'answer-id'
        assert (operation/'answer-events').stat().st_size > 0
        observe(record, 'answer')
        bind()
        proof = execute(prepare(stack, 'resume', '3.42.1'))['proof']
        assert proof['publication_revision'] == 794 and proof['sha256'] == sha
        assert proof['previous_response_id'] == pending['rid']
        assert execute(prepare(stack, 'local', '3.55.1'))['proof'] == proof
        observe(record, 'end')
    actions = record['actions']
    events = [r for a in actions for r in a['rows']]
    assert [r['request'] for r in events if 'request' in r] == [
        'call-create', 'call-lookup', 'call-get', 'answer-create', 'answer-get']
    assert sum('read' in r for r in events) == 1
    for item in record['observations']:
        assert not any(item['beta'].values())
    end = record['observations'][-1]
    assert end['alpha']['admitted'] == 2 and end['alpha']['reserved'] == 0
    assert end['alpha']['tokens'] == end['prompt'] + end['generated']
    print('confirmed revision', proof['publication_revision'], 'total tokens', end['alpha']['tokens'], flush=True)
