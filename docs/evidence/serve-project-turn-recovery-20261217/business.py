"""Two project reads through verified native TLS, with three client process exits."""
from contextlib import closing
from http.client import HTTPSConnection
from pathlib import Path
import hashlib
import json
import re
import ssl
import subprocess
import time


def run(port, ca, keys, model, out, get, proc, ingress, leaf, limitfd):
    stage = Path(__file__).resolve().parent
    paths = json.loads((stage/'paths.json').read_bytes())['sdks']
    root = stage.parents[1]
    record = 'docs/evidence/serve-storage-guard-release-20261216/issued.json'
    digest = hashlib.sha256((root/record).read_bytes()).hexdigest()
    assert digest == 'be7e45cd3dbf0e3a4283d247138621eb343b0a192fb09efd8738a904c7b11fc0'
    result = dict(model_pid=proc.pid, ingress_pid=ingress.pid, requests=[], answers={},
                  observations=[], actions=[], config=dict(tenant='alpha', record=record, model=model, sha256=digest))
    def save():
        text = json.dumps(result, indent=2)
        assert not any(k in text for k in keys.values())
        (out/'business.json').write_text(text+'\n')

    def watch(label):
        assert proc.poll() is None and ingress.poll() is None and get('/readyz')[0] == 200
        status, buf = get('/metrics')
        assert status == 200
        def metric(k):
            return int(float(re.search(rb'^q4t_'+k.encode()+rb' ([0-9.eE+-]+)$', buf, re.M)[1]))
        status, raw = get('/v1/config')
        assert status == 200
        jobs = json.loads(raw)['responses_background']
        return dict(label=label, ready=200, jobs=jobs, generated=metric('generation_tokens_total'),
                    prompt=metric('prompt_tokens_total'), active=metric('structured_workers_active'),
                    body=metric('request_body_bytes'), events=(leaf/'memory.events').read_text())

    def idle(label):
        for _ in range(130):
            row = watch(label)
            if (not any(row['jobs'][k] for k in ('owned','queued','running','uncertain','input_bytes','input_reserved_bytes'))
                    and row['active'] == row['body'] == 0):
                result['observations'].append(row)
                save()
                return row
            time.sleep(.2)
        raise AssertionError(row)

    def step(job, sdk, action, start=False):
        cfg = dict(action=action, start=start, path=str(out/job), allowance=12-len(result['requests']),
                   token=keys['alpha'], ca=str(ca), url=f'https://127.0.0.1:{port}/v1',
                   config=result['config'], caps=caps)
        done = subprocess.run([paths['python-'+sdk], '-IB', stage/'action.py'],input=json.dumps(cfg),
                              timeout=50, capture_output=True, text=True)
        rows = list(map(json.loads, done.stdout.splitlines()))
        result['actions'].append(dict(job=job, action=action, start=start, code=done.returncode, rows=rows))
        result['requests'].extend([dict(row,job=job) for row in rows if 'request' in row])
        save()
        assert done.returncode == (74 if action.startswith(('drop-','cut-')) else 0), (job,action,done.stderr[-1400:])
        assert len(result['requests']) <= 12
        return rows[-1]

    first = idle('baseline')
    with closing(HTTPSConnection('127.0.0.1',port,timeout=20,context=ssl.create_default_context(cafile=ca))) as conn:
        conn.request('GET','/v1/capabilities',headers={'authorization':'Bearer '+keys['alpha']})
        response = conn.getresponse()
        data = json.loads(response.read(1<<20))
        assert response.status == 200
    result['requests'].append(dict(request='capabilities',method='GET',status=200))
    result['caps'] = caps = dict(responses=dict(creation_receipt=data['responses']['creation_receipt']))
    assert caps['responses']['creation_receipt']['retention_seconds']==86400
    # No ID supplied by the driver. Switch SDK versions across each recovery.
    first_state = step('poll','3.55.1','start',True)
    assert first_state['pending'] in ('queued','in_progress')
    idle('poll-call')
    assert step('poll','2.8.1','cut-answer-id')['saved']=='answer-id'
    idle('poll-answer')
    proof = step('poll','3.42.1','resume')['proof']
    assert step('poll','2.33.0','resume')['proof']==proof
    result['answers']['poll'] = proof
    idle('poll-done')
    assert step('lost','2.8.1','drop-call-create',True)['http']==200
    idle('lost-call')
    assert step('lost','3.55.1','drop-answer-create')['http']==200
    idle('lost-answer')
    proof=step('lost','2.33.0','resume')['proof']
    assert step('lost','3.42.1','resume')['proof']==proof
    result['answers']['lost'] = proof
    idle('lost-done')
    assert sum('read' in r for a in result['actions'] for r in a['rows'])==2
    assert all(v['publication_revision']==792 and v['sha256']==digest for v in result['answers'].values())
    assert len(result['requests'])==9 and len(result['actions'])==8
    prev=first
    for row in result['observations'][1:]:
        assert row['events']==first['events']
        for key in ('generated','prompt'):
            if row['label'].endswith('-done'):
                assert row[key]==prev[key]
            else:
                assert row[key]>prev[key]
        prev=row
    result['status']='PASS'
    save()
    return result
