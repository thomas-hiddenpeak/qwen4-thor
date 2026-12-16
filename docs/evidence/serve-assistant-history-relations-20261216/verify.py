"""Verify the offline comparison with the standard library on any host."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from relations import cases, request


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.name.endswith('.gz') else data)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check_planner(record):
    identity = record['build']
    probe = HERE.parent/'serve-chat-tool-presence-20261214/plan.cpp'
    assert identity['test_sources'] == {'probe.cpp': digest(probe)}
    prior = read(HERE.parent/'serve-chat-argument-budgets-20261216/tests.json.gz')['build']
    for key in ('compiler', 'source_manifest', 'inputs', 'previous', 'changed', 'linked'):
        assert identity[key] == prior[key]
    assert identity['inputs'] == 1152 and len(identity['linked']) == 14
    assert len(identity['sha256']) == 64 and not record['compiler_warnings']
    raw = ''.join(json.dumps(request(msg), ensure_ascii=False) + '\n' for _, msg in cases())
    plan = read(HERE/'native.json.gz')
    assert plan['inputs'] == sha256(raw.encode()).hexdigest()
    rows = plan['results']
    assert len(rows) == 56 and rows.keys() == dict(cases()).keys()
    assert all(bool(r.get('prompt')) != ('error' in r) for r in rows.values())
    rejected = {name: row['error']['param'] for name, row in rows.items() if 'error' in row}
    assert len(rejected) == 27
    assert sum(p.endswith('.reasoning') for p in rejected.values()) == 5
    assert rejected['both-invalid'] == 'messages[1].annotations[0].url_citation.end_index'
    assert rejected['null-content-2'] == 'messages[1].annotations'
    assert all(name not in rejected for name in ('refusal-all', 'mixed-at-end',
               'include-parts', 'null-alias-cited', 'empty-all', 'pair-8'))
    return {name: rejected.get(name) for name in rows}


def check_paths(record, native):
    names = {'text', 'messages', 'vision', 'chat', 'preflight', 'stored', 'application'}
    assert record['positions'].keys() == names
    for name in names:
        wire = name in {'stored', 'application'}
        before, after = record['before'], record['after']
        plain, companion = 'draft-' + name, 'companion-' + name
        assert before[plain] == before[companion] == after[plain]
        prior = {key: wire or key != 'null-content-2' for key in native}
        assert before[companion] == prior
        assert after[companion] == {key: not error for key, error in native.items()}
        assert record['positions'][name].keys() == native.keys()
        for key, position in record['positions'][name].items():
            expected = native[key]
            if expected and wire:
                expected = expected.replace('messages[1]', 'data[0]')
            if expected and name == 'preflight':
                expected = 'request.' + expected
            assert position == expected


def check_delivery(record):
    issue = HERE.parent/'serve-storage-guard-release-20261216'
    pub = read(issue/'issued.json')['publication']
    assert pub['publication_revision'] == 792
    current = digest(ROOT/'docs/serve-openapi-bundle-v1.json')
    assert current == record['openapi'] and not record['model_starts']
    for name, package in read(issue/'registration/packages.json').items():
        installed = record['installed'][name]
        assert installed['manifest'] == pub[name] == package['manifest_sha256']
        assert installed['openapi'] == package['openapi_sha256'] == record['prior_openapi']
        assert installed['openapi'] != current
    for suite, count in [('history_association', 14), ('chat_annotations', 8), ('stored_history', 6)]:
        log = record['logs']['test_' + suite]
        assert log.rstrip().endswith('OK') and f'Ran {count} tests' in log
    failed = record['logs']['test_stored_history-first']
    assert 'FileNotFoundError' in failed and 'change-validation.json' in failed
    assert 'Ran 0 tests' in failed and record['exit']['test_stored_history-first'] == 1
    assert all(record['exit'][name] == 0 for name in
               ('test_stored_history', 'test_history_association', 'test_chat_annotations', '--check'))


if __name__ == '__main__':
    observation = read(HERE/'observations.json.gz')
    check_paths(observation, check_planner(observation))
    check_delivery(observation)
    print('Verified 56 planner decisions across 7 paths and 28 affected tests. rev792 remains separate.')
