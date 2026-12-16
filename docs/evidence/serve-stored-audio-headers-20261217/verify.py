"""Check the client package, offline exchanges and isolated source upgrade."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from cases import cases
from tools.ci.client_handoff import FILES
from tools.project_tasks import engine, migration, store


def read(name):
    raw = (HERE / name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def migration_evidence(meta):
    thor = read('thor.json')
    assert thor['arch'] == 'aarch64' and 'Thor' in thor['model'] and thor['model_starts'] == 0
    assert thor['isolated_sqlite'] and thor['standalone'] == meta['final_archive_sha256']
    assert thor['writer'] == read('../serve-chat-prefix-recovery-20261217/thor.json')['reader_digest']
    assert thor['reader_digest'] == store.digest(engine.sources())
    history = thor['common_sources']
    assert list(history) == [str(n) for n in range(764, 768)]
    assert len(set(history.values())) == 4 and history['767'] == (HERE/'base.txt').read_text().strip()
    assert read('sources.json') == {'767': history['767']}
    releases = json.loads((ROOT/migration.REGISTRY).read_bytes())['releases']
    old = releases[-1]
    assert old['source_commit'] == history['767']
    assert old['archive_sha256'] == digest(HERE/'pr767-source.tar.gz')
    assert store.digest(old['runtime_sources']) == thor['writer']
    assert {p for p,h in engine.sources().items() if old['runtime_sources'][p]!=h} == {
        migration.REGISTRY, 'tools/examples/chat_client.py'}
    with tarfile.open(HERE/'pr767-source.tar.gz') as source:
        members = source.getmembers()
        assert len(members) == 18 and all(m.isfile() for m in members)
        assert {m.name:sha256(source.extractfile(m).read()).hexdigest() for m in members} == {
            'pr767/source/'+p:h for p,h in old['runtime_sources'].items()}
        registry = json.load(source.extractfile('pr767/source/'+migration.REGISTRY))
        assert registry['releases'] == releases[:-1]
    checked = thor['checked']
    assert checked['verified_snapshot'] and not checked['repeated_tool_reads']
    assert checked['altered_source']=='runtime_unsupported' and checked['explicit_known_result_model_calls']==1
    phases = {'completed':'COMPLETED', 'wire':'REQUEST_UNKNOWN',
              'tool_result':'TOOLS_PENDING', 'tool_returned':'TOOL_UNKNOWN'}
    assert set(checked['tasks']) == set(phases)
    for key,status in phases.items():
        task = checked['tasks'][key]
        assert task['after'] == task['before'] == status
        assert task['saved_tool_results'] == int(key in ('completed','tool_result'))


def check(rows, expected):
    failures = set('''one-pad ext-bad-guid ext-short ext-bad-cb empty-data missing-data
                      no-fmt two-fmt two-data bad-riff-size short-last truncated short-fmt
                      over-chunks zero-tag short adts ftyp unknown declared-wav declared-mp3'''.split())
    assert set(rows) == {'before', 'after'}
    assert len(expected) == 116 and sum(v['valid'] for v in expected.values()) == 32
    for phase, clients in rows.items():
        assert set(clients) == {'python', 'node-6.34.0', 'node-7.47.0'}
        for readings in clients.values():
            assert readings.keys() == expected.keys()
            assert sum(row[2] for row in readings.values()) == 134
            for name, case in expected.items():
                wrong = name.removesuffix('-original') in failures
                assert not (wrong and case['valid'])
                accept = case['valid'] or (phase == 'before' and wrong)
                saved, fetched, gets = readings[name]
                assert saved is accept and fetched is accept and gets == len(case['pages'])


def main():
    meta = read('readback.json')
    previous = read('../serve-chat-prefix-recovery-20261217/readback.json')
    assert meta['previous_archive_sha256'] == previous['final_archive_sha256']
    assert meta['files'] == {k:digest(ROOT/k) for k in FILES}
    assert meta['changed'] == [k for k in FILES if meta['files'][k]!=previous['files'][k]] == [FILES[1],FILES[3]]
    migration_evidence(meta)
    logs = read('tests.json.gz')
    assert not logs['short----check-semantics.log']
    assert logs['exits.json'] == {'upgrade': 0, 'test_tasks': 0, 'test_migration': 0}
    for name,n in [('short-examples-test_chat_client.py',126), ('short-serve_protocol-test_bridge.py',16),
                   ('short-serve_protocol-test_client_receipts.py',23), ('short--tools.ci.test_check_change',30),
                   ('short-serve_protocol-test_chat_audio.py',9), ('short-serve_protocol-test_stored_history.py',14),
                   ('test_tasks',26), ('test_migration',18)]:
        log = logs[name+'.log']
        assert f'Ran {n} tests' in log and log.strip().endswith('OK')
    js = logs['short-js-test_chat_client.mjs.log']
    assert all('# '+v+'\n' in js for v in ('pass 130','fail 0','cancelled 0','skipped 0'))
    expected = cases()
    result = read('results.json.gz')
    check(result, expected)
    for label, name, index, value in [('python', 'one-pad', 0, True),
                                      ('node-6.34.0', 'mp3-id3-original', 1, False),
                                      ('node-7.47.0', 'split-nine-original', 2, 1),
                                      ('python', 'declared-wav', 1, True)]:
        changed = deepcopy(result)
        changed['after'][label][name][index] = value
        try:
            check(changed, expected)
        except AssertionError:
            continue
        raise AssertionError('Changed decision or missing page accepted')
    print('PASS 392 tests, 348 pairs of restores and 402 simulated GETs per version, 4 isolated upgrades')


if __name__ == '__main__':
    main()
