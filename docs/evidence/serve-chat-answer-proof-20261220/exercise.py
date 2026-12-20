"""Run one tool turn and one answer. Lose the answer and restart at two boundaries."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import time

from tools.examples import response_project_receipt as app


def project(record, keys, model, front, get, bind, tls, sdks, out):
    stage = Path(__file__).resolve().parent
    url = f'https://127.0.0.1:{front}/v1'
    ca = str(tls['certificate'])
    caps = app.chat_client.ChatClient(url, api_key=keys['alpha'], ca_file=ca).capabilities(model=model)
    record['receipt'] = caps['application_state']['stored_chat_creation_receipt']
    path = 'docs/evidence/serve-combined-delivery-20261217/issued.json'
    sha = sha256(Path(path).read_bytes()).hexdigest()
    assert sha == '43ffb1a8d8b2a676c0b748c66f5c32d1151c69648b2698624019afe80527ba83'
    config = dict(tenant='alpha', model=model, record=path, sha256=sha)
    operation = out/'project'

    def snapshot(label):
        for _ in range(80):
            status, raw = get('/metrics')
            assert status == 200
            values = dict(line.rsplit(' ', 1) for line in raw.decode().splitlines() if line.startswith('q4t_'))
            row = dict(label=label, prompt=int(values['q4t_prompt_tokens_total']),
                       generated=int(values['q4t_generation_tokens_total']))
            for tenant in keys:
                def metric(key):
                    return int(values[f'q4t_client_rate_{key}{{client="{tenant}"}}'])
                row[tenant] = dict(admitted=metric('admitted_total'), tokens=metric('settled_tokens_total'),
                                   reserved=metric('reserved_tokens'))
            if not row['alpha']['reserved']:
                record['observations'].append(row)
                return
            time.sleep(.1)
        raise TimeoutError('unsettled quota')

    snapshot('start')
    for action in ('drop', 'commit', 'resume', 'local'):
        cfg = dict(action=action, path=str(operation), url=url, token=keys['alpha'], ca=ca,
                   config=config, caps=None if action == 'local' else caps)
        with subprocess.Popen([sys.executable, '-IB', stage/'action.py'], text=True, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                raw, errors = proc.communicate(json.dumps(cfg), timeout=96)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise
        assert all(k not in raw for k in keys.values()) and len(raw) < 65536
        rows = [json.loads(line) for line in raw.splitlines()]
        record['actions'].append(dict(name=action, pid=proc.pid, code=proc.returncode, rows=rows))
        print(action, proc.returncode, [r['request'] for r in rows if 'request' in r], flush=True)
        if proc.returncode != (74 if action in ('drop', 'commit') else 0):
            if not any(k in errors for k in keys.values()):
                (out/'child-error.log').write_text(errors)
            raise RuntimeError('client failed: ' + action)
        assert (operation/'final').exists() == (action in ('resume', 'local'))
        assert (operation/'answer-tip').exists() == (action != 'drop')
        snapshot(action)
    record['version'] = app._load(operation/'intent')['version']
    record['history'] = app._load(operation/'answer-tip')['digest']
    record['final'] = app._load(operation/'final')
    assert record['final']['answer']['publication_revision'] == 794
    assert record['final']['history'] == record['history']
    print('confirmed revision 794', flush=True)
