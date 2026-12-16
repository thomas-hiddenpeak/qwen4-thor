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
    assert thor['writer'] == read('../serve-stored-audio-headers-20261217/thor.json')['reader_digest']
    assert thor['reader_digest'] == store.digest(engine.sources())
    history = thor['common_sources']
    assert list(history) == [str(n) for n in range(768, 770)]
    assert len(set(history.values())) == 2 and history['769'] == (HERE/'base.txt').read_text().strip()
    assert read('sources.json') == {'769': history['769']}
    releases = json.loads((ROOT/migration.REGISTRY).read_bytes())['releases']
    old = releases[-1]
    assert old['source_commit'] == history['769']
    assert old['archive_sha256'] == digest(HERE/'pr769-source.tar.gz')
    assert store.digest(old['runtime_sources']) == thor['writer']
    assert {p for p,h in engine.sources().items() if old['runtime_sources'][p]!=h} == {
        migration.REGISTRY, 'tools/examples/chat_client.py'}
    with tarfile.open(HERE/'pr769-source.tar.gz') as source:
        members = source.getmembers()
        assert len(members) == 18 and all(m.isfile() for m in members)
        assert {m.name:sha256(source.extractfile(m).read()).hexdigest() for m in members} == {
            'pr769/source/'+p:h for p,h in old['runtime_sources'].items()}
        registry = json.load(source.extractfile('pr769/source/'+migration.REGISTRY))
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


def check_native():
    build = read('probe-build.json')
    native = read('../serve-dense-json-admission-20261217/native.json')
    assert build['source_manifest'] == native['source_manifest']
    assert build['inputs'] == native['sources'] == 1156
    assert build['linked']['libq4t_server.a'] == native['server']
    assert build['test_sources'] == {'probe.cpp': digest(HERE/'probe.cpp')}
    sources = read('native-sources.json')
    assert len(sources) == 71
    assert sources['50000000'] == dict(native='source 0 2 50000000',
        sha='3ee52d390104440e9b36e82e9762719837166a516c7ef6490275e073c9b2b536')
    assert sources['50000001'] == dict(native='413 file_input_capacity_exceeded',
        sha='7d36ef1c8f54fdcbbc26cd44e021fa65638255f1703e63ca23a8d01d0ce0559f')
    matrix = read('matrix.json.gz')
    assert set(matrix) == {'before', 'after'}
    admitted = set("""one inline cache 31 32 split32 plus-image mixed namelimit idlimit magic
                      extension upper ok mime255 short-header pdf-magic-wins short-brand heic
                      truncated-atom 50000000""".split())
    routes = set("""vision application application-original chat preflight stored stored-original
                    helper helper-original ref-chat ref-preflight""".split())
    assert {k for k,v in sources.items() if v['native'].startswith('source ')} == admitted
    for phase, table in matrix.items():
        assert table.keys() == sources.keys()
        mismatches = []
        for k, row in table.items():
            assert row == dict(sources[k], checks=row['checks'])
            assert row['checks'].keys() == routes
            for flag in row['checks'].values():
                assert type(flag) is bool
                if flag != (k in admitted):
                    assert flag
                    mismatches.append(k)
        assert (len(mismatches), len(set(mismatches))) == (
            (419, 39) if phase == 'before' else (0, 0))


def check(rows, expected):
    failures = set("""33 split33 too-many-plus-image mixed-over video-mime video-name raw-not-pdf
                      zip zip-empty ole rtf ebml ftyp extended-brand quicktime quicktime-large""".split())
    assert set(rows) == {'before', 'after'}
    assert len(expected) == 138 and sum(v['valid'] for v in expected.values()) == 40
    for phase, clients in rows.items():
        assert set(clients) == {'python', 'node-6.34.0', 'node-7.47.0'}
        for client, readings in clients.items():
            missed = failures if client == 'python' else failures | {'raw-empty', 'empty-uri'}
            assert readings.keys() == expected.keys()
            assert sum(row[2] for row in readings.values()) == 143
            for name, case in expected.items():
                wrong = name.removesuffix('-original') in missed
                assert not (wrong and case['valid'])
                accept = case['valid'] or (phase == 'before' and wrong)
                saved, fetched, gets = readings[name]
                assert saved is accept and fetched is accept and gets == len(case['pages'])


def main():
    meta = read('readback.json')
    previous = read('../serve-stored-audio-headers-20261217/readback.json')
    assert meta['previous_archive_sha256'] == previous['final_archive_sha256']
    assert meta['files'] == {k:digest(ROOT/k) for k in FILES}
    assert meta['changed'] == [k for k in FILES if meta['files'][k]!=previous['files'][k]] == [FILES[1],FILES[3]]
    migration_evidence(meta)
    logs = read('tests.json.gz')
    check_native()
    assert logs['first_parallel_exit'] == 1 and 'FileExistsError' in logs['first_run']
    assert '登记 rev792' in logs['short----check.log']
    assert logs['short-jobs'][-1][-2:] == ['tools/serve_protocol/build_contract.py', '--check']
    assert logs['contract_exit'] == 0 and not logs['contract_check']
    assert logs['exits.json'] == {'upgrade': 0, 'test_tasks': 0, 'test_migration': 0, 'compare': 0}
    for name,n in [('short-examples-test_chat_client.py',127), ('short-serve_protocol-test_bridge.py',16),
                   ('short-serve_protocol-test_client_receipts.py',23), ('short--tools.ci.test_check_change',30),
                   ('short-serve_protocol-test_chat_audio.py',9), ('short-serve_protocol-test_stored_history.py',14),
                   ('short-serve_protocol-test_file_inputs.py',4),
                   ('short-serve_protocol-test_history_association.py',22), ('test_tasks',26), ('test_migration',18)]:
        log = logs[name+'.log']
        assert f'Ran {n} tests' in log and log.strip().endswith('OK')
    js = logs['short-js-test_chat_client.mjs.log']
    assert all('# '+v+'\n' in js for v in ('pass 131','fail 0','cancelled 0','skipped 0'))
    expected = cases()
    result = read('results.json.gz')
    check(result, expected)
    for label, name, index, value in [('python', 'zip', 0, True),
                                      ('node-6.34.0', 'inline-original', 1, False),
                                      ('node-7.47.0', 'split33-original', 2, 1),
                                      ('python', 'quicktime', 1, True)]:
        changed = deepcopy(result)
        changed['after'][label][name][index] = value
        try:
            check(changed, expected)
        except AssertionError:
            continue
        raise AssertionError('Changed decision or missing page accepted')
    print('PASS 420 tests, 781 file comparisons, 414 pairs of restores and 429 simulated GETs per version, 4 isolated upgrades')


if __name__ == '__main__':
    main()
