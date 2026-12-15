"""Bind each MCP policy-only change to the recorded SDK wire and replay cursor."""
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / 'serve-response-mcp-result-20261215'


def read(path):
    return json.loads((HERE / path).read_bytes())


def main():
    runpy.run_path(str(PREVIOUS / 'verify.py'))['main']()
    driver = runpy.run_path(str(HERE / 'replay.py'))
    original = driver['BASE']['cases']()
    cases = driver['cases']()
    positives = {'direct', 'approval', 'approved', 'denied', 'lost-tool-receipt', 'complete',
                 'family', 'allow', 'approval_family', 'never_read', 'priority', 'unmatched',
                 'explicit', 'direct_caller'}
    assert len(cases) == 41 and {k for k, c in cases.items() if c['valid']} == positives
    for case in cases.values():
        # Only request controls vary. No synthetic tool execution was substituted.
        assert any(all(row[k] == case[k] for k in ('raw', 'stream', 'mode', 'id', 'start'))
                   for row in original.values() if row['valid'])
    bundled, before, current = [read(n + '.json') for n in ('bundled', 'before', 'current')]
    assert bundled['readers'] == read(PREVIOUS / 'bundled.json')['readers']
    prev = read(PREVIOUS / 'current.json')
    assert before['readers'] == prev['readers']
    assert set(current['readers']) == set(before['readers'])
    for name, digest in current['readers'].items():
        assert digest == read('change-validation.json')['inputs']['tools/serve_responses/' + name]
        assert digest != before['readers'][name]
    assert read('directory.json') == dict(read(PREVIOUS / 'directory.json'), readers=current['readers'])
    assert read('result.json') == dict(prev, readers=current['readers'])
    for capture in (bundled, before, current):
        assert capture['input_sha256'] == sha256(json.dumps(cases).encode()).hexdigest()
        assert capture['results'].keys() == prev['results'].keys()
        for sdk, results in capture['results'].items():
            assert results.keys() == cases.keys()
            for label, case in cases.items():
                ok = capture is not current or label in positives
                cursor = None
                if case['mode'] == 'lookup':
                    cursor = 5 if capture is bundled else 1
                if case['mode'] == 'stream':
                    cursor = 74 if ok else (case['start'] or 1)
                assert results[label] == [ok, cursor], (sdk, label, results[label])
    py, js = [(HERE / (lang + '.txt')).read_text() for lang in ('python', 'node')]
    assert 'Ran 94 tests' in py and py.strip().endswith('OK') and 'test_mcp_selector_approval' in py
    assert 'MCP selectors and approval' in js and 'ℹ pass 89\nℹ fail 0' in js and 'ℹ skipped 0' in js
    print('Six SDKs, 14 valid controls and 27 mismatched request policies each. 183 reader tests.')


if __name__ == '__main__':
    main()
