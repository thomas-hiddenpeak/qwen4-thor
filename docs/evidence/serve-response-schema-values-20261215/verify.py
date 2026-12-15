"""Verify the real project answer, its value-only mutations and all SDK outcomes."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TOOLS = HERE.parent / 'serve-function-arguments-20261215'
sys.path.insert(0, str(HERE))
from replay import READER, SOURCE, cases


def read(path):
    return json.loads(path.read_bytes())


def main():
    runpy.run_path(str(SOURCE / 'verify.py'))['main']()
    versions = READER['VERSIONS']
    assert len(versions) == 6
    before, old, after, tools = [read(HERE / (k + '.json')) for k in ('before','bundled','current','tools')]
    original = read(TOOLS / 'current.json')
    assert before['readers'] == original['readers']
    assert old['readers'] == read(TOOLS / 'bundled.json')['readers']
    assert after['readers'] == tools['readers']
    assert tools['results'] == original['results'] and set(tools['results']) == versions
    assert len(tools['results']) == 6 and all(len(r) == 120 for r in tools['results'].values())
    assert tools['input_sha256'] == original['input_sha256']
    inputs = cases()
    digest = sha256(json.dumps(inputs).encode()).hexdigest()
    assert len(inputs) == 40 and sum(r['valid'] for r in inputs.values()) == 8
    for table in (before, old, after):
        assert table['input_sha256'] == digest and set(table['results']) == versions
        for sdk, rows in table['results'].items():
            assert rows.keys() == inputs.keys()
            for label, row in inputs.items():
                mode, variant = label.split('/')
                assert row['valid'] == (variant in ('original','equivalent'))
                success, error = {'get':(None,None), 'sse':(42,1), 'suffix':(42,41), 'recover':(1,1)}[mode]
                ok = row['valid'] or table is not after
                assert rows[label] == [ok, success if ok else error], (sdk,label,rows[label])
    plan = read(HERE / 'plan.json')
    previous = read(TOOLS / 'plan.json')
    assert plan['format'] == previous['format'] == 'q4t-incremental-distribution-v2'
    assert plan['publication_revision'] == previous['publication_revision'] == 784
    assert plan['live_workers'] == previous['live_workers']
    assert set(plan['roles']) == {'primary','fallback'}
    for role, source in plan['roles'].items():
        reference = previous['roles'][role]
        assert len(source['files']) == 203 and len(source['changes']) == 2
        assert set(after['readers']) == {'stream_client.py','stream_client.mjs'}
        for name, pin in after['readers'].items():
            key = 'engine/clients/tools/serve_responses/' + name
            assert pin == sha256((ROOT / 'tools/serve_responses' / name).read_bytes()).hexdigest()
            assert source['changes'][key] == old['readers'][name]
            assert reference['files'][key] == before['readers'][name] != pin
            reference['files'][key] = pin
        assert source == reference
    python = (HERE / 'python.log').read_text().splitlines()
    node = (HERE / 'node.log').read_text().splitlines()
    assert sum(line.endswith(' ... ok') for line in python) == 90 and python[-1] == 'OK'
    assert all('ℹ ' + name in node for name in ('pass 85','fail 0','skipped 0'))
    print('Verified 40 schema and 120 tool cases per SDK on six SDKs, cursor positions and both plans.')


if __name__ == '__main__':
    main()
