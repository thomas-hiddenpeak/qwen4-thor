"""Check the extracted client delivery against the paired, network-free observations."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from cases import fixtures
from tools.serve_audit.stored_write_matrix import METADATA

root = here.parents[2]


def identity():
    current = json.loads((here/'readback.json').read_bytes())
    previous = json.loads((here.parent/METADATA/'readback.json').read_bytes())
    assert previous['final_archive_sha256'] == current['previous_archive_sha256'] != current['final_archive_sha256']
    assert current['files'].keys() == previous['files'].keys() and len(current['files']) == 8
    changed = {p for p, sha in current['files'].items() if sha != previous['files'][p]}
    assert changed == set(current['changed']) == {
        'tools/examples/chat_client.py', 'tools/serve_responses/stream_client.py',
        'tools/serve_responses/stream_client.mjs'}
    assert all(hashlib.sha256((root/p).read_bytes()).hexdigest() == sha for p, sha in current['files'].items())


def tests(data):
    assert len(data['commands']) == len(data['logs']) == 10
    total = 0
    for command in data['commands']:
        test = Path(command[-1])
        log = data['logs'][f'check-{test.parent.name}-{test.name}.log']
        if test.suffix == '.py':
            assert log.rstrip().endswith('OK')
            total += int(re.search(r'^Ran (\d+) tests ', log, re.M)[1])
        elif test.suffix == '.mjs':
            assert all('# '+k+' 0' in log for k in ('fail', 'cancelled', 'skipped', 'todo'))
            total += int(re.search(r'^# pass (\d+)', log, re.M)[1])
        else:
            assert test.name == '--check-semantics' and not log
    assert total == 668


def controls(rows, previous):
    expected = []
    for path in ('capabilities', 'config', 'chat/preflight', 'requests/cancel'):
        for mode in ('builtin', 'injected'):
            for delta in (0, 1, -1):
                if not delta or (previous and mode == 'injected'):
                    result = 'accepted'
                elif mode == 'builtin' and delta == 1:
                    result = 'IncompleteRead'
                else:
                    result = 'ProtocolError'
                expected.append([mode, path, delta, result, 1])
    assert rows == expected


def targets(source, previous):
    versions = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                'node-6.34.0', 'node-7.47.0'}
    assert source.keys() == versions | {'controls'}
    targets = {r['kind']: '/gateway'+r['target'] for r in fixtures()['rows']}
    assert targets.keys() == {'chat', 'create', 'conversation', 'append'}
    total = Counter()
    for sdk in versions:
        modes = ('sync', 'async') if sdk.startswith('python-') else ('async',)
        expected = {(mode, conf, kind) for mode in modes
                    for conf in ('plain', 'defaults', 'base_query') for kind in targets}
        for mode, config, kind, outcome, sent in source[sdk]:
            expected.remove((mode, config, kind))
            if config == 'plain':
                assert outcome == 'accepted' and sent == [targets[kind]]
            elif previous:
                assert outcome == 'accepted' and len(sent) == 1
                assert '?extra=1' in sent[0] and sent[0] != targets[kind]
            else:
                assert outcome == 'rejected' and sent == []
            total[config] += 1
        assert not expected
    assert total == {'plain': 40, 'defaults': 40, 'base_query': 40}


if __name__ == '__main__':
    identity()
    data = json.loads(gzip.decompress((here/'results.json.gz').read_bytes()))
    tests(data)
    for phase in ('before', 'after'):
        controls(data[phase]['controls'], phase == 'before')
        targets(data[phase], phase == 'before')
    print('PASS 668 tests, 24 paired controls, 40 preserved targets and 80 refused before transport')
