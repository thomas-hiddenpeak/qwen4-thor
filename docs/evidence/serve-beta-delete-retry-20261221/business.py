"""Isolated deletion tests for disposable Responses. Never target an existing ID."""
from contextlib import closing
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import ssl
import subprocess
import time


HERE = Path(__file__).resolve().parent
MULTI = 'responses_multi_agent=v1'
UNKNOWN = 'stored_write_outcome_unknown'


def attempt(paths, origin, ca, key, rid, sdk, mode, loss, multi):
    cfg = dict(origin=origin, ca=str(ca), key=key, sdk=sdk, mode=mode, id=rid,
               loss=loss, beta=MULTI if multi else None)
    cmd = (['node', HERE/'retry.mjs', paths[sdk]] if mode == 'node' else
           [paths[sdk], '-IB', HERE/'retry.py'])
    result = subprocess.run(cmd, input=json.dumps(cfg).encode(), stdout=subprocess.PIPE,
                            check=True, timeout=22,
                            env=dict(os.environ, NODE_EXTRA_CA_CERTS=str(ca)))
    report = json.loads(result.stdout)
    assert len(report['calls']) == 2
    assert report['status'] == 409 and report['code'] == UNKNOWN
    first, retry = report['calls']
    if loss == 'after':
        assert first['status'] == 200
        assert first['body'] == dict(id=rid, object='response.deleted', deleted=True)
    else:
        assert 'status' not in first
    assert retry['status'] == 409 and retry['retry'] == ['false']
    return report


def run(port, ca, keys, model, out, get, proc, ingress):
    paths = json.loads((HERE/'paths.json').read_bytes())
    origin = 'https://127.0.0.1:' + str(port)
    tls = ssl.create_default_context(cafile=str(ca))
    log = []
    issued = HERE.parents[1]/'docs/evidence/serve-combined-delivery-20261217/issued.json'
    pub = json.loads(issued.read_bytes())['publication']
    instruction = ('Return only the decimal revision from this q4t release record. ' +
                   json.dumps(dict(publication_revision=pub['publication_revision'],
                                   desired=pub['desired'])))
    generations = requests = 0

    def reserve(n):
        nonlocal requests
        assert proc.poll() is None and ingress.poll() is None
        assert requests + n <= 40
        requests += n
        time.sleep(0.13)

    def save(event):
        log.append(event)
        (out/'events.json').write_text(json.dumps(log, indent=2) + '\n')

    def call(name, target, status, *, data=None, tenant='alpha', multi=False):
        nonlocal generations
        method = 'GET' if data is None else 'POST'
        reserve(1)
        headers = {'Authorization': 'Bearer ' + keys[tenant]}
        if multi:
            headers['OpenAI-Beta'] = MULTI
        if data is not None:
            assert generations < 4
            generations += 1
            headers['Content-Type'] = 'application/json'
        with closing(HTTPSConnection('127.0.0.1', port, timeout=45, context=tls)) as conn:
            conn.request(method, target, None if data is None else json.dumps(data), headers)
            response = conn.getresponse()
            body = json.loads(response.read(1 << 20))
        save(dict(name=name, tenant=tenant, method=method, path=target,
                  beta=headers.get('OpenAI-Beta'), input=data, status=response.status, body=body))
        assert response.status == status, (name, response.status, body.get('error', {}).get('code'))
        return body

    for i, (sdk, mode, multi) in enumerate([('python-3.55.1', 'sync', False),
                                            ('node-7.47.0', 'node', True)]):
        tag = 'agent' if multi else 'plain'
        data = dict(model=model, input=instruction, temperature=0, store=True,
                    reasoning=dict(effort='none'), max_output_tokens=64)
        obj = call(tag+'-create', '/v1/responses?beta=true', 200, data=data, multi=multi)
        rid = obj['id']
        assert rid.startswith('resp_') and obj['status'] == 'completed'
        target = '/v1/responses/' + rid + '?beta=true'
        if not i:
            call('foreign', target, 404, tenant='beta')
        before = call(tag+'-before', target, 200, multi=multi)
        for label in sorted(paths):
            for kind in (('node',) if label.startswith('node-') else ('sync', 'async')):
                use_agent = (label, kind) in [('node-7.47.0', 'node'), ('python-3.55.1', 'async')]
                if use_agent != multi:
                    continue
                reserve(1)
                save(attempt(paths, origin, ca, keys['alpha'], rid, label, kind, 'before', multi))
        assert call(tag+'-retained', target, 200, multi=multi) == before
        reserve(2)
        save(attempt(paths, origin, ca, keys['alpha'], rid, sdk, mode, 'after', multi))
        call(tag+'-gone', target, 404, multi=multi)
    reply = call('chat', '/v1/chat/completions', 200, tenant='beta', data=dict(
        model=model, messages=[dict(role='user', content=instruction)], temperature=0, seed=42,
        max_tokens=32, stream=False, chat_template_kwargs=dict(enable_thinking=False)))
    choice = reply['choices'][0]
    assert choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == str(pub['publication_revision'])
    assert len(log) == 22 and requests == 24 and generations == 3
    assert proc.poll() is None and ingress.poll() is None and get('/readyz')[0] == 200
    return dict(requests=requests, generations=generations, events=log)
