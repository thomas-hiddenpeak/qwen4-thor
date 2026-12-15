"""Bind original Assistants streams, their SDK outcomes and the affected source region."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import augmented, events, HISTORY, image_controls, inputs, ROOT, SDKS

CLIENT = ROOT / 'tools/serve_responses'
PACKAGE = HERE.parent / 'serve-reader-provider-release-20261215/registration/packages.json'
PREVIEW = HERE.parent / 'serve-rev786-handoff-20261215'


def read(path):
    return json.loads((HERE / path).read_bytes())


def verify_sources(old, new):
    assert old == read(PREVIEW / 'directory.json')['readers']
    assert old == read(HERE.parent / 'serve-response-terminal-20261215/policy.json')['readers']
    tails = json.loads(gzip.decompress((HERE / 'previous-tails.json.gz').read_bytes()))
    for name, marker in [('stream_client.py', b'def _assistant_annotation('),
                         ('stream_client.mjs', b'function assistantAnnotation(')]:
        source = (CLIENT / name).read_bytes()
        prefix = source[:source.index(marker)]
        assert sha256(prefix + tails[name].encode()).hexdigest() == old[name]
        assert sha256(source).hexdigest() == new[name] != old[name]


def verify():
    before, after = read('before.json'), read('after.json')
    packages = read(PACKAGE)
    matrix = read(HISTORY / 'matrix.json')
    original, changed = augmented(SDKS[0])
    assert len(original) == 37 and len(changed) == 20
    assert set(before) == {'primary', 'fallback', 'source'}
    for role, row in before.items():
        assert row['node'] == row['python'] == dict.fromkeys(changed, 1)
        if role != 'source':
            for name, value in row['readers'].items():
                assert packages[role]['client_files']['tools/serve_responses/' + name] == value
    verify_sources(before['source']['readers'], after['source']['readers'])
    direct = after['source']['python']
    assert direct == after['source']['node'] and direct.keys() == changed.keys()
    reader = runpy.run_path(str(CLIENT / 'stream_client.py'))['read_assistant_messages']
    for name, case in changed.items():
        try:
            reader(events(case['sse']), **case['options'])
        except ValueError as exc:
            assert 'Assistant' in str(exc) and str(exc) == direct[name]
        else:
            raise AssertionError(name)
    assert set(after['sdks']) == set(matrix) == set(SDKS)
    calls, early = 0, 0
    for sdk, observed in after['sdks'].items():
        rows, mutations = augmented(sdk)
        controls = image_controls(sdk)
        assert observed['inputs'] == inputs(sdk)
        assert observed['result']['version'] == sdk.split('-', 1)[1]
        cases, failures = observed['result']['cases'], observed['sdk_errors']
        assert set(cases).isdisjoint(failures) and len(cases) + len(failures) == 59
        assert cases.keys() | failures.keys() == (rows | mutations | controls).keys()
        assert {k: cases[k] for k in rows} == matrix[sdk]['cases']
        assert Counter(cases[k]['messages'] for k in rows) == {
            0: 2, 1: 16, 'missing_terminal': 2, 'rejected': 17}
        python = sdk.startswith('python')
        assert set(failures) == ({'out_of_position', 'missing_terminal_part'} if python else set())
        for record in failures.values():
            assert record['requests'] == 2 and record['sync'] == record['asynchronous'] == {
                'error': 'IndexError', 'method': '_emit_sse_event',
                'statement': 'content = event.data.content[self._current_message_content_index]'}
            early += 2
        for name in mutations.keys() - failures.keys():
            assert cases[name]['messages'] == 'rejected'
        assert len(controls) == 2 and all(cases[k]['messages'] == 1 for k in controls)
        assert all(r['requests'] == (2 if python else 1) for r in cases.values())
        calls += sum(r['requests'] for r in (cases | failures).values())
    assert calls == 590 and early == 16
    assert 'IndexError: list index out of range' in (HERE / 'first-sdk.log').read_text()
    assert 'ValueError not raised' in (HERE / 'first-test.log').read_text()
    python_log = (HERE / 'python.log').read_text()
    node_log = (HERE / 'node.log').read_text()
    assert python_log.count(' ... ok\n') == 12 and python_log.endswith('OK\n')
    assert 'ℹ pass 11\n' in node_log and 'ℹ fail 0\n' in node_log


if __name__ == '__main__':
    verify()
    print('Verified 20 direct rejections in two readers and 590 SDK calls including 16 SDK errors.')
