"""Offline verification. Optional flags rerun schema validation or a native planner."""
import argparse
from collections import Counter
import csv
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WIRES = HERE.parent/'serve-tool-stream-20261108/business-01'
ISSUED = HERE.parent/'serve-inference-contract-release-20261214/issued.json'
IDENTITY = HERE.parent/'serve-history-alias-projection-20261214'
REQUEST = ROOT/'docs/serve-chat-request-v1.schema.json'
BUNDLE = ROOT/'docs/serve-openapi-bundle-v1.json'
sys.path.insert(0, str(HERE))
from cases import ERROR, PUBLISHED, requests


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def error_path(group, key):
    if group == 'legacy':
        fixed = {'concurrent':'parallel_tool_calls', 'modern.strict':'functions[0].strict',
                 'reply.name':'messages[2].name'}
        if key in fixed:
            return fixed[key]
        if key == 'null.tool_choice':
            return None
    if key.startswith('null.') and key[5:] in ERROR:
        return key[5:]
    if group != 'legacy':
        if key.startswith('function.') and key != 'function.strict':
            return 'tools[0].'+key
        if key.startswith('reply.'):
            return f"messages[{3 if group == 'parallel' else 2}]."+key[6:]
    return None


def table(rows):
    output = io.StringIO()
    writer = csv.writer(output, lineterminator='\n')
    writer.writerow(['shape', 'case', 'official_schema', 'q4t_schema', 'accepted', 'error_param',
                     'choice', 'legacy_output', 'parallel', 'stream', 'same_plan_as_base'])
    for name, row in sorted(rows.items()):
        group, key = name.split('/')
        baseline = rows.get(group+'/base', rows[group+'/auto'])['native']
        current = row['native']
        accepted = 'error' not in current
        writer.writerow([group, key, row['official'], row['schema'], accepted,
                         current.get('error', {}).get('param',''),
                         *[current.get(k,'') for k in ('choice','legacy','parallel','stream')],
                         current == baseline if accepted else ''])
    return output.getvalue()


def check_plans(rows):
    paths = requests(WIRES)
    assert len(paths) == len(rows) == 252 and rows.keys() == paths.keys()
    assert len(set(map(encode, paths.values()))) == 249
    assert len(PUBLISHED) == 26
    for name, body in paths.items():
        group, key = name.split('/')
        row = rows[name]
        assert encode(row['request']) == encode(body)
        path = error_path(group, key)
        actual = row['native']
        assert row['bundle'] is row['schema'] is ('error' not in actual) is (path is None), name
        if path is not None:
            error = actual['error']
            assert error['param'] == path and error['code'] == 'invalid_request', name
            assert error['type'] == 'invalid_request_error' and error['message']
        else:
            assert actual['legacy'] is (group == 'legacy'), name
            assert actual['parallel'] is (group != 'legacy' and key != 'serial'), name
            assert actual['stream'] is (key == 'stream'), name
            assert actual['choice'] == {'none':1, 'required':2, 'allowed':2, 'named':3}.get(key, 0)
            assert actual['restricted'] is (key == 'allowed'), name
            assert actual['named_tool'] == ('read_project_record' if key == 'named' else '')
            assert actual['choices'] == 1 and actual['store'] is False
            if key == 'all' or key.startswith('null.') or key.startswith('assistant.'):
                if key == 'null.tools' and group in ('history','parallel'):
                    continue
                assert actual == rows[group+'/base']['native'], name
    assert sum(row['official'] for row in rows.values()) == 193
    assert sum(row['schema'] for row in rows.values()) == 217
    assert {k for k, r in rows.items() if r['official'] and not r['schema']} == {
        'legacy/concurrent', 'legacy/modern.strict'}
    for group in ('declare','history','parallel','legacy'):
        plan = lambda key: rows[group+'/'+key]['native']
        assert plan('base') == plan('auto')
        for field in PUBLISHED:
            row = rows[group+'/null.'+field]
            assert row['official'] and row['schema']
        if group in ('history','parallel'):
            assert plan('omit.tools') == plan('empty.tools') == plan('null.tools')
        if group != 'legacy':
            assert plan('base')['structural_tag']
            settings = [plan(key) for key in ['function.strict','omit.strict','strict.false']]
            assert len({p['prompt'] for p in settings}) == 3
            assert all(not p['active'] and not p['structural_tag'] for p in settings)
            assert all({k:v for k,v in p.items() if k != 'prompt'} ==
                       {k:v for k,v in settings[0].items() if k != 'prompt'} for p in settings)
    for key in ('auto','named','required','none','stream','serial'):
        old = rows['migrate/'+key]
        assert old['request']['messages'] == rows['legacy/base']['request']['messages']
        expected = rows['participant/'+key]['native']
        ordinary = dict(rows['modern/'+key]['native'])
        ordinary['prompt'] = ordinary['prompt'].replace(
            '<tool_response>\n','<tool_response>\nname="read_project_record"\n',1)
        assert expected == old['native'] == ordinary
        assert 'q4t_legacy_' not in expected['prompt']
        assert expected['prompt'].count(old['request']['messages'][2]['content']) == 1


def recheck_schemas(rows, official):
    from jsonschema import Draft202012Validator as Validator
    assert digest(official) == read(ISSUED)['method_reference']['official']

    def chat(doc, path):
        value = doc['paths'][path]['post']['requestBody']['content']['application/json']['schema']
        return Validator(dict(components=doc['components'], allOf=[value]))

    validators = dict(official=chat(read(official), '/chat/completions'),
                      schema=Validator(read(REQUEST)), bundle=chat(read(BUNDLE), '/v1/chat/completions'))
    for key, row in rows.items():
        for label, check in validators.items():
            assert check.is_valid(row['request']) == row[label], (key, label)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--official', type=Path)
    args.add_argument('--planner', type=Path)
    options = args.parse_args()
    rows = read(HERE/'observed.json.gz')
    check_plans(rows)
    assert table(rows).encode() == (HERE/'matrix.csv').read_bytes()
    build = read(HERE/'source.json')
    assert digest(HERE/'plan.cpp') == build['driver']
    assert set(build['published']) == {'primary', 'fallback'}
    assert set(build['published'].values()) == {digest(BUNDLE)}
    assert build['official'] == read(ISSUED)['method_reference']['official']
    host = read(IDENTITY/'host.json')
    assert build['production'] == host['program'] and build['protocol'] == host['protocol']
    source = read(IDENTITY/'protocols.json.gz')['candidate']
    assert len(source) == build['inputs'] == 1152
    assert all(digest(ROOT/k) == v for k, v in source.items())
    prior = read(HERE/'first-legacy.json.gz')
    assert len(prior) == 50
    assert Counter(r['native']['error']['param'] for r in prior.values()) == {
        'functions[0].strict':48, 'parallel_tool_calls':2}
    assert prior['legacy/base'] == rows['legacy/modern.strict']
    if options.official:
        recheck_schemas(rows, options.official)
    if options.planner:
        batch = {encode(row['request']):row['native'] for row in rows.values()}
        result = subprocess.run([options.planner], input=('\n'.join(batch)+'\n').encode(),
                                check=True, capture_output=True, timeout=45)
        assert [json.loads(raw) for raw in result.stdout.splitlines()] == list(batch.values())
    print('PASS 252 conditional checks, 249 distinct inputs, 217 admitted and 35 field errors. '
          'Two legacy schema differences retained.')


if __name__ == '__main__':
    main()
