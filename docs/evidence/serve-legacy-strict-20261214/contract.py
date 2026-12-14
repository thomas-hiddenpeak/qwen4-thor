"""Replay only legacy inputs, including the original rejected declarations."""
from collections import Counter
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OLD = HERE.parent/'serve-chat-tool-presence-20261214'
EXTRA = {'legacy-history-array': 'messages[0].function_call.arguments',
         'legacy-invalid-stop': 'stop', 'legacy-invalid-format': 'response_format.type'}
sys.path.insert(0, str(ROOT))
from tools.serve_protocol.cases import cases


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def encode(item):
    return json.dumps(item, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def inputs():
    old = read(OLD/'first-legacy.json.gz')
    assert Counter(r['native']['error']['param'] for r in old.values()) == {
        'functions[0].strict': 48, 'parallel_tool_calls': 2}
    data = {k: r['request'] for k, r in old.items()}
    data.update({r['id']: json.loads(r['fixture']['raw'])
                 for r in cases() if r['id'].startswith('legacy-') and r['id'] not in EXTRA})
    return data


def collect(planner):
    from jsonschema import Draft202012Validator as Validator
    checks = {key: Validator(read(ROOT/f'docs/serve-{key}-request-v1.schema.json'))
              for key in ('chat', 'vision')}
    api = read(ROOT/'docs/serve-openapi-bundle-v1.json')
    request = api['paths']['/v1/chat/completions']['post']['requestBody']
    checks['bundle'] = Validator(dict(components=api['components'],
        allOf=[request['content']['application/json']['schema']]))
    requests = inputs()
    batch = list(dict.fromkeys(map(encode, requests.values())))
    run = subprocess.run([planner], input=('\n'.join(batch)+'\n').encode(),
        check=True, capture_output=True, timeout=60, env=dict(os.environ, CUDA_VISIBLE_DEVICES=''))
    plans = dict(zip(batch, map(json.loads, run.stdout.splitlines()), strict=True))
    return {key: dict(request=req, native=plans[encode(req)],
                      **{label: check.is_valid(req) for label, check in checks.items()})
            for key, req in requests.items()}


def verify(rows):
    old = read(OLD/'observed.json.gz')
    expected = {r['id']: r for r in cases() if r['id'].startswith('legacy-')}
    data = inputs()
    assert data.keys() == rows.keys()
    for name, item in rows.items():
        assert encode(item['request']) == encode(data[name])
        plan = item['native']
        ok = 'error' not in plan
        assert item['chat'] == item['bundle'] == item['vision'], name
        if name in expected:
            spec = expected[name]
            assert ok is spec['expected'], (name, plan.get('error'))
            if spec['shape_expected'] is not None:
                assert item['chat'] is spec['shape_expected'], name
        else:
            baseline = old[name]['native']
            assert ok is ('error' not in baseline) is item['chat'], name
            if ok:
                assert plan['legacy'] and not plan['parallel']
                for key in ('choice', 'named_tool', 'stream', 'choices', 'store'):
                    assert plan[key] == baseline[key], (name, key)
                if name != 'legacy/none':
                    assert plan['structural_tag'], name
            else:
                assert plan['error']['param'] == baseline['error']['param'], name
                assert plan['error']['code'] == 'invalid_request'
    for key, value in [('on', True), ('off', False), ('null', None)]:
        row = rows['legacy-strict-'+key]
        assert row['request']['functions'][0]['strict'] is value
        assert row['vision'] and row['chat'] and row['native']['legacy']
        assert not row['native']['parallel']
    assert rows['legacy-strict-on']['native']['structural_tag']
    for key, path in [('bad-type', 'strict'), ('open-schema', 'parameters.additionalProperties')]:
        item = rows['legacy-strict-'+key]
        assert item['native']['error']['param'] == 'functions[0].'+path
        assert item['chat'] is item['vision'] is (key == 'open-schema')
    total = sum('error' not in row['native'] for k, row in rows.items() if k.startswith('legacy/'))
    assert total == 44
    prior = read(HERE/'prior.json.gz')
    assert set(prior) == {'legacy-conflict-stop', 'legacy-conflict-json', 'legacy-history-bad-json'}
    assert all(row == rows[k]['native'] for k, row in prior.items())
    assert prior['legacy-conflict-json']['json_output']
    assert '"arguments":"[1]"' in prior['legacy-history-bad-json']['prompt']
    negatives = read(HERE/'negative.json')
    assert {row['id'] for row in negatives} == EXTRA.keys()
    assert expected.keys() == {k for k in rows if k.startswith('legacy-')} | EXTRA.keys()
    for row in negatives:
        assert row['passed'] and not row['shape_accepted'] and not row['native']['accepted']
        assert not expected[row['id']]['expected']
        assert row['native']['response']['error']['param'] == EXTRA[row['id']]
    print(f'PASS 50 historical declarations ({total} accepted, six original field errors), '
          f'{len(expected)} legacy protocol cases')


if __name__ == '__main__':
    if len(sys.argv) == 3:
        result = collect(Path(sys.argv[1]))
        with Path(sys.argv[2]).open('xb') as out:
            out.write(gzip.compress(encode(result).encode(), mtime=0))
    else:
        result = read(HERE/'observed.json.gz')
    verify(result)
