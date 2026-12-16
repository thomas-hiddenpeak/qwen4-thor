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
from cases import cases
from tools.ci.client_handoff import FILES
from tools.project_tasks import engine, migration, store


def read(name):
    raw = (HERE / name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check(rows, expected):
    assert len(rows) == len(expected) == 34
    assert len({r['name'] for r in rows}) == 34
    for row, case in zip(rows, expected, strict=True):
        sends = ['lookup' if case['lookup'] else 'create'] * case['sends']
        assert row == dict(name=case['name'], sent=sends, outcome=case['expected'])
    assert Counter(k for r in rows for k in r['sent']) == {'create': 4, 'lookup': 26}
    actual = Counter(r['outcome'] for r in rows)
    assert actual['42'] == 4 and actual['792'] == 2 and actual['unknown'] == 3
    assert actual['invalid'] == 23 and rows[4]['outcome'] == rows[5]['outcome']
    assert rows[4]['outcome'].startswith('call_chatcmpl-auto-')


def migration_evidence(meta):
    thor = read('thor.json')
    assert thor['arch'] == 'aarch64' and 'Thor' in thor['model'] and thor['model_starts'] == 0
    assert thor['isolated_sqlite'] and thor['standalone'] == meta['final_archive_sha256']
    assert thor['writer'] == read('../serve-chat-answer-lookup-20261216/thor.json')['reader_digest']
    assert thor['reader_digest'] == store.digest(engine.sources())
    history = thor['common_sources']
    assert list(history) == [str(n) for n in range(740, 761)]
    assert len(set(history.values())) == 21 and history['760'] == (HERE/'base.txt').read_text().strip()
    assert read('sources.json') == {'760': history['760']}
    releases = json.loads((ROOT/migration.REGISTRY).read_bytes())['releases']
    old = releases[-1]
    assert old['source_commit'] == history['760']
    assert old['archive_sha256'] == digest(HERE/'pr760-source.tar.gz')
    assert store.digest(old['runtime_sources']) == thor['writer']
    assert {p for p,h in engine.sources().items() if old['runtime_sources'][p]!=h} == {
        migration.REGISTRY, 'tools/examples/chat_client.py'}
    with tarfile.open(HERE/'pr760-source.tar.gz') as source:
        members = source.getmembers()
        assert len(members) == 18 and all(m.isfile() for m in members)
        assert {m.name:sha256(source.extractfile(m).read()).hexdigest() for m in members} == {
            'pr760/source/'+p:h for p,h in old['runtime_sources'].items()}
        registry = json.load(source.extractfile('pr760/source/'+migration.REGISTRY))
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
    previous = read('../serve-cancelled-stream-binding-20261217/readback.json')
    assert meta['previous_archive_sha256'] == previous['final_archive_sha256']
    assert meta['files'] == {k:digest(ROOT/k) for k in FILES}
    assert meta['changed'] == [k for k in FILES if meta['files'][k]!=previous['files'][k]] == [FILES[1],FILES[3]]
    migration_evidence(meta)
    logs = read('tests.json.gz')
    for name,n in [('first-examples-test_chat_client.py',123),
                   ('first-serve_protocol-test_bridge.py',16),
                   ('first-serve_protocol-test_client_receipts.py',23),
                   ('test_tasks',26), ('test_migration',18)]:
        log = logs[name+'.log']
        assert f'Ran {n} tests' in log and log.strip().endswith('OK')
    js = logs['first-js-test_chat_client.mjs.log']
    assert all('# '+v+'\n' in js for v in ('pass 127','fail 0','cancelled 0','skipped 0'))
    assert not logs['first----check-semantics.log']
    expected = cases()['rows']
    results = read('results.json.gz')
    assert set(results) == {'python','node-6.34.0','node-7.47.0'}
    for rows in results.values():
        check(rows,expected)
        for index,change in [(1,dict(sent=['create'])), (3,dict(sent=['lookup']*2)),
                             (5,dict(outcome='another-tool')), (8,dict(outcome='42')),
                             (-1,dict(sent=['lookup']))]:
            bad = deepcopy(rows)
            bad[index].update(change)
            try:
                check(bad,expected)
            except AssertionError:
                continue
            raise AssertionError('Accepted altered client evidence')
    print('PASS 289 client and bridge cases, 44 recovery cases, 102 archived cases, '
          '4 isolated upgrades and 15 evidence mutations.')


if __name__ == '__main__':
    main()
