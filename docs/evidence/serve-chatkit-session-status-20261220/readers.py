"""Read-only SDK status checks on real projections and individual alterations."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[2] / 'tools/serve_responses'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0')


def cases():
    data = json.loads((HERE/'thor.json').read_bytes())['business']
    rows = {v['name']: v['projection'] for v in data['requests'] if 'projection' in v}
    base = rows['sdk-status']
    caps = dict(chatkit=dict(selector='chatkit_beta=v1', session_status=data['contract']))
    result = []

    def add(name, expected, obj=base, raw=None, code=200, headers=None, service=caps, **override):
        spec = dict(id=obj['id'], expires_at=obj['expires_at'])
        spec.update(override)
        result.append(dict(name=name, want=expected, spec=spec, caps=service, code=code,
                           raw=json.dumps(obj) if raw is None else raw, headers=headers or {}))

    for name, obj in rows.items():
        add(name, obj['status'], obj)
    add('rev794', 'blocked', service=dict(chatkit=dict(selector='chatkit_beta=v1')))
    for key, value in [('method', 'POST'), ('path', '/cancel'), ('client_secret', True),
                       ('retention_after_expiry_seconds', 1)]:
        altered = dict(data['contract'], **{key:value})
        add(key, 'blocked', service=dict(chatkit=dict(caps['chatkit'], session_status=altered)))
    for name, change in [('slash', dict(id='cksess_a/cancel')), ('query', dict(id='cksess_b?test=1')),
                         ('no-session', dict(id='cksess_')), ('size', dict(id='cksess_' + 'a'*122)),
                         ('expired-input', dict(expires_at=0)), ('missing', dict(expires_at=None)),
                         ('coerced', dict(expires_at=True))]:
        add(name, 'blocked', **change)
    for key, value in [('id', 'cksess_other'), ('object', 'chatkit.session'), ('client_secret', 'redacted'),
                       ('expires_at', base['expires_at']+1), ('status', 'canceled'), ('user', 'hidden')]:
        add('wrong-'+key, 'reject', raw=json.dumps(dict(base, **{key:value})))
    for field in base:
        add('absent-'+field, 'reject', raw=json.dumps({k:v for k,v in base.items() if k != field}))
    raw = json.dumps(base)
    add('duplicate', 'reject', raw=raw[:-1] + r',"sta\u0074us":"cancelled"}')
    add('precision', 'reject', raw=raw.replace(str(base['expires_at'])+'}', str(base['expires_at'])+'.0000000001}'))
    add('partial', 'reject', code=206)
    add('wrong-media', 'reject', headers={'content-type':'text/plain'})
    add('redirect', '307', code=307, headers={'location':'/v1/chatkit/sessions/cksess_other/status'})
    for code in (401, 404, 429, 503):
        add(str(code), str(code), code=code, raw='{"error":{"code":"fixture"}}')
    add('disconnect', 'lost', code=0)
    assert len({r['name'] for r in result}) == len(result)
    return result


def collect(sdk):
    payload = json.dumps(cases()).encode()

    def probe(tag):
        cmd = ([sdk[tag], '-IB', HERE/'probe.py', SOURCE] if tag.startswith('python-')
               else ['node', HERE/'probe.mjs', SOURCE, sdk[tag]])
        return json.loads(subprocess.check_output(cmd, input=payload, timeout=40))

    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS, pool.map(probe, TAGS), strict=True))


def check(data):
    assert set(data) == set(TAGS)
    totals = Counter()
    for tag, record in data.items():
        language, version = tag.split('-')
        assert record['version'] == version
        for mode in (['sync', 'async_'] if language == 'python' else ['node']):
            actual = record[mode]
            assert set(actual) == {r['name'] for r in cases()}
            for row in cases():
                name, want = row['name'], row['want']
                verdict, sent = actual[name]
                route = '/v1/chatkit/sessions/' + row['spec']['id'] + '/status'
                expect = [] if want == 'blocked' else [['GET', route, '0', 'chatkit_beta=v1', '']]
                assert (verdict, sent) == (want, expect), (tag, mode, name, verdict, sent)
                totals[want] += 1
    print('SDK checks', totals.total(), dict(totals))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--output', type=Path)
    opts = parser.parse_args()
    if opts.sdk:
        data = collect(json.loads(opts.sdk.read_bytes()))
        if opts.output:
            with opts.output.open('xb') as out:
                out.write(gzip.compress(json.dumps(data).encode(), mtime=0))
    else:
        data = json.load(gzip.open(HERE/'observed.json.gz'))
    check(data)
