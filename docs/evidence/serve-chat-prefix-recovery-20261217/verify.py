"""Check the client package, offline exchanges and isolated source upgrade."""
from collections import Counter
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
from cases import cases, formats, conflicts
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
    assert thor['writer'] == read('../serve-chat-receipt-client-20261217/thor.json')['reader_digest']
    assert thor['reader_digest'] == store.digest(engine.sources())
    history = thor['common_sources']
    assert list(history) == [str(n) for n in range(761, 764)]
    assert len(set(history.values())) == 3 and history['763'] == (HERE/'base.txt').read_text().strip()
    assert read('sources.json') == {'763': history['763']}
    releases = json.loads((ROOT/migration.REGISTRY).read_bytes())['releases']
    old = releases[-1]
    assert old['source_commit'] == history['763']
    assert old['archive_sha256'] == digest(HERE/'pr763-source.tar.gz')
    assert store.digest(old['runtime_sources']) == thor['writer']
    assert {p for p,h in engine.sources().items() if old['runtime_sources'][p]!=h} == {
        migration.REGISTRY, 'tools/examples/chat_client.py'}
    with tarfile.open(HERE/'pr763-source.tar.gz') as source:
        members = source.getmembers()
        assert len(members) == 18 and all(m.isfile() for m in members)
        assert {m.name:sha256(source.extractfile(m).read()).hexdigest() for m in members} == {
            'pr763/source/'+p:h for p,h in old['runtime_sources'].items()}
        registry = json.load(source.extractfile('pr763/source/'+migration.REGISTRY))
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


def main():
    meta = read('readback.json')
    previous = read('../serve-chat-receipt-client-20261217/readback.json')
    assert meta['previous_archive_sha256'] == previous['final_archive_sha256']
    assert meta['files'] == {k:digest(ROOT/k) for k in FILES}
    assert meta['changed'] == [k for k in FILES if meta['files'][k]!=previous['files'][k]] == [FILES[1],FILES[3]]
    migration_evidence(meta)
    tests()
    samples()
    clients = {'python', 'node-6.34.0', 'node-7.47.0'}
    results = read('results.json.gz')
    first = read('filtered-before.json')
    assert set(first) == clients and all(set(rows) == clients for rows in results.values())
    expected, extra, changed = cases()['rows'], formats()['rows'], conflicts()['rows']
    assert [len(v) for v in (expected, extra, changed)] == [84, 92, 16]
    assert len({r['name'] for r in expected + extra + changed}) == 192
    for client in clients:
        original = first[client]
        assert [r['name'] for r in original] == ['review-'+str(i) for i in range(5)]
        assert [r['outcome'] for r in original] == ['match'] + ['invalid'] * 4
        assert all(r['sent'] == ['GET'] for r in original)
        rows = results['receipts'][client]
        check(rows, expected)
        assert Counter(v for r in rows for v in r['sent']) == {'POST': 38, 'GET': 18}
        tally = Counter(r['outcome'] for r in rows)
        assert tally['42'] == 18 and tally['invalid'] == 56 and tally['unknown'] == 1
        assert sum(n for k,n in tally.items() if k.startswith('call_chatcmpl-auto-')) == 9
        old = results['formats'][client]
        assert [r['name'] for r in old if r['outcome'] == 'invalid'] == [
            'stored-'+str(i) for i in range(10)]
        assert all(r['sent'] == ['GET'] for r in old)
        fixed = results['stored'][client]
        assert [r['name'] for r in fixed] == ['stored-'+str(i) for i in range(10)]
        corrected = {r['name']:r for r in fixed}
        check([corrected.get(r['name'], r) for r in old], extra)
        check(results['conflicts'][client], changed)
        for index, patch in [(0, dict(sent=['POST', 'POST'])), (2, dict(outcome='other')),
                             (10, dict(sent=['GET'])), (-1, dict(outcome='42'))]:
            wrong = deepcopy(rows)
            wrong[index].update(patch)
            try:
                check(wrong, expected)
            except AssertionError:
                continue
            raise AssertionError('Accepted changed receipt')
    print('PASS 295 client and bridge tests, 44 task tests, 576 client replays, 4 isolated upgrades')


def check(rows, expected):
    for row, sample in zip(rows, expected, strict=True):
        assert row == dict(name=sample['name'], sent=[sample['method']] * sample['sends'],
                           outcome=sample['expected'])


def tests():
    logs = read('tests.json.gz')
    assert 'generated contract drift' in logs['first----check-semantics.log']
    assert not logs['updated----check-semantics.log']
    assert logs['first_parallel_exit'] == 1
    assert logs['exits.json'] == {'upgrade': 0, 'test_migration': 0, 'test_tasks': 0}
    assert logs['final-exit.json'] == {'format': 0, 'receipts': 0, 'reader': 0, 'migration': 0}
    assert logs['staged_runtime']['checked'] == read('thor.json')['checked']
    assert read('first-package.json')['final_archive_sha256'] != read('thor.json')['standalone']
    for name,n in [('updated-examples-test_chat_client.py',126),
                   ('first-serve_protocol-test_bridge.py',16),
                   ('first-serve_protocol-test_client_receipts.py',23),
                   ('exit-test_tasks',26), ('exit-test_migration',18)]:
        log = logs[name+'.log']
        assert f'Ran {n} tests' in log and log.strip().endswith('OK')
    js = logs['updated-js-test_chat_client.mjs.log']
    assert all('# '+v+'\n' in js for v in ('pass 130','fail 0','cancelled 0','skipped 0'))


def samples():
    records = read('../serve-chat-creation-receipt-20261217/unit.json.gz')['offline']
    assert len(records) == 13 and sum(r['events'] for r in records) == 79
    for sample, record in zip(read('formats.json.gz'), records, strict=True):
        assert sample['name'] == record['name']
        assert sha256(sample['wire'].encode()).hexdigest() == record['wire_sha256']
        source = json.dumps(sample['row'], sort_keys=True).encode()
        assert sha256(source).hexdigest() == record['source_sha256']


if __name__ == '__main__':
    main()
