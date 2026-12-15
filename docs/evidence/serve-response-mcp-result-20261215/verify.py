"""Verify known MCP outputs, failures, SDK conversions and recovery positions."""
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent


def read(name):
    return json.loads((HERE / name).read_bytes())


def main():
    driver = runpy.run_path(str(HERE / 'replay.py'))
    previous = driver['PREVIOUS']
    proof = runpy.run_path(str(previous / 'verify.py'))
    proof['main']()
    rows = driver['cases']()
    valid = {'approved', 'denied', 'lost-tool-receipt', 'direct', 'complete', 'resume', 'lookup',
             'pending', 'plain', 'legacy', 'mcp_protocol_error', 'http_error', 'reported',
             'reported_legacy', 'reported_stream'}
    assert len(rows) == 40 and {k for k, v in rows.items() if v['valid']} == valid
    versions = proof['VERSIONS']
    status = [json.loads(s) for s in (HERE / 'py-fields.jsonl').read_text().splitlines()]
    assert len(status) == 4 and {r['sdk'] for r in status} == {v for v in versions if v.startswith('python-')}
    for r in status:
        if r['sdk'].startswith('python-3.'):
            assert r['type'] == 'int' and type(r['value']) is int and r['value'] == 1
        else:
            assert r['type'] == 'bool' and r['value'] is True
    bundled, before, first, current = [read(name + '.json') for name in ('bundled', 'before', 'first', 'current')]
    assert bundled['readers'] == read(previous / 'bundled.json')['readers']
    assert before['readers'] == read(previous / 'current.json')['readers']
    receipt = read('change-validation.json')
    assert set(first['readers']) == set(current['readers']) == set(bundled['readers'])
    for name, digest in current['readers'].items():
        assert digest == receipt['inputs']['tools/serve_responses/' + name]
        assert len({digest, bundled['readers'][name], before['readers'][name], first['readers'][name]}) == 4
    assert read('directory.json') == dict(read(previous / 'current.json'), readers=current['readers'])
    for sample in (bundled, before, first, current):
        assert sample['input_sha256'] == sha256(json.dumps(rows).encode()).hexdigest()
        assert set(sample['results']) == versions
        for sdk, results in sample['results'].items():
            assert results.keys() == rows.keys()
            for label, case in rows.items():
                ok = sample is bundled or sample is before or label in valid
                if sample is first and label == 'stored/bad_status' and sdk.startswith('python-3.'):
                    ok = True
                cursor = None
                if case['mode'] == 'lookup':
                    cursor = 5 if sample is bundled else 1
                if case['mode'] == 'stream':
                    cursor = 74 if ok else (case['start'] or 1)
                assert results[label] == [ok, cursor], (sdk, label, results[label])
    py, js = [(HERE / (lang + '.txt')).read_text() for lang in ('python', 'node')]
    assert 'Ran 93 tests' in py and py.strip().endswith('OK') and 'test_mcp_receipts_keep' in py
    assert 'MCP receipts keep' in js and 'ℹ pass 88\nℹ fail 0' in js and 'ℹ skipped 0' in js
    print('Six SDKs, 15 controls, 25 adverse cases each. Two initial misses preserved. 181 reader tests.')


if __name__ == '__main__':
    main()
