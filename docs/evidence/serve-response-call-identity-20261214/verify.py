"""Reconcile the native records and check streaming tool identity without dispatch."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import ROOT, cases
from reader import read
from sdk import fixtures


def load(name):
    return json.loads((HERE / (name + '.json')).read_bytes())


def main():
    rows = cases()
    expected = {k: row['valid'] for k, row in rows.items()}
    assert len(expected) == 44 and sum(expected.values()) == 12
    native = {k: row for k, row in rows.items() if 'wire' in row}
    assert len(native) == 9 and sum(len(row['events']) for row in native.values()) == 128
    assert native['truncated']['resource']['status'] == 'incomplete'
    assert native['truncated']['resource']['output'] == []
    assert native['program-custom']['resource']['output'][-1]['caller']['type'] == 'program'
    assert native['async-function']['resource']['output'][0]['async'] is True
    assert [v['type'] for v in native['mixed']['resource']['output'][:2]] == [
        'function_call', 'custom_tool_call']
    assert load('before')['verdicts'] == dict.fromkeys(expected, True)
    packages = load('../serve-observer-mov-release-20261213/registration/packages')
    installed = load('before')['readers']
    assert set(installed) == {'primary', 'fallback'}
    for role, readers in installed.items():
        assert set(readers) == {'tools/serve_responses/stream_client.' + ext for ext in ('py', 'mjs')}
        assert all(packages[role]['client_files'][k] == digest for k, digest in readers.items())
    assert read(ROOT / 'tools/serve_responses', 'after') == expected == load('after')
    selected = {k: row['valid'] for k, row in fixtures().items()}
    assert set(native) <= set(selected) and len(selected) == 19 and sum(selected.values()) == 10
    sdk = load('sdk')
    assert set(sdk) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                        'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    assert all(row == selected for row in sdk.values())
    print('44 cases, 32 rejected, 128 interruption points, six SDKs, two installed reader sets')


if __name__ == '__main__':
    main()
