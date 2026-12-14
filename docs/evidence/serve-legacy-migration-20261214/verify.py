"""Check the conversion, mock SDK exchanges and Thor task journals without a model."""
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from replay import capture, load, plans, requests
from tools.project_tasks import engine, migration, store


def read(path):
    return json.loads(path.read_bytes())


def check_clients():
    source = load('serve-chat-tool-presence-20261214/observed.json.gz')
    native = load(HERE.name+'/native.json.gz')
    converted = plans()
    assert len(native) == 5 and converted.keys() == native.keys()
    assert all(actual == source['migrate/'+name]['native'] for name, actual in native.items())
    assert len(read(ROOT/'tests/fixtures/legacy_functions.json')['invalid']) == 24
    assert 'Ran 4 tests' in (HERE/'python.log').read_text() and (HERE/'python.log').read_text().strip().endswith('OK')
    assert '# pass 4' in (HERE/'node.log').read_text() and '# fail 0' in (HERE/'node.log').read_text()
    rows = capture()
    _, _, calls = requests(rows)
    for key in ['python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0']:
        result = read(HERE/(key+'.json'))
        assert result['version'] == key.split('-')[1]
        assert result['requests'] == [r['request_sha256'] for r in rows]
        assert result['calls'] == [c.call_id for c in calls]
        assert result['answer'] == 'docs/MODEL.md\ndocs/ARCHITECTURE.md'
        if key.startswith('python'):
            assert result['strict_sdk']
        else:
            assert set(result['checked']) == set(native)
    print('PASS five migration plans and six SDK clients with the original two-call SSE and final answer')


def check_tasks():
    host = read(HERE/'thor.json')
    info = read(HERE/'upgrade.json')
    assert host['model_starts'] == 0 and host['prior'] == info['commit']
    assert host['planner'] == read(HERE.parent/'serve-legacy-strict-20261214/planner.json')['program']
    entry, = [row for row in read(ROOT/migration.REGISTRY)['releases'] if row.get('source_commit') == info['commit']]
    assert entry['archive_sha256'] == info['archive_sha256'] == sha256((HERE/'source-history.tar.gz').read_bytes()).hexdigest()
    assert entry['evidence'] == str((HERE/'source-history.tar.gz').relative_to(ROOT))
    old, current = entry['runtime_sources'], engine.sources()
    assert info['source_digest'] == store.digest(old) == read(HERE.parent/'serve-chat-http-contract-20261214/upgrade.json')['reader_digest']
    assert info['reader_digest'] == store.digest(current)
    name = 'tools/project_tasks/engine.py'
    assert old[name] == host['prior_engine'] and current[name] == host['updated_engine']
    assert sorted(k for k in old if old[k] != current[k]) == info['affected'] == [migration.REGISTRY, name]
    check = info['checked']
    assert check['verified_snapshot'] and check['altered_source'] == 'runtime_unsupported'
    assert check['repeated_tool_reads'] == 0 and check['explicit_known_result_model_calls'] == 1
    assert {v['before'] for v in check['tasks'].values()} == {
        'COMPLETED','TOOLS_PENDING','REQUEST_UNKNOWN','TOOL_UNKNOWN'}
    assert all(v['before'] == v['after'] for v in check['tasks'].values())
    assert read(HERE/'before-tasks.json') == dict(state='COMPLETED', configured_parallel=False, requests=2,
                                                reads=2,outcome='ANSWERED')
    assert read(HERE/'after-tasks.json') == dict(state='FAILED', configured_parallel=False, requests=1,
                                               reads=0,outcome='response_or_business_contract')
    recovery = read(HERE/'recovered.json')
    assert recovery['unchanged_wires'] == 14
    expected = dict(response=('RESPONSE_SAVED','FAILED',0),plan=('TOOLS_PENDING','FAILED',0),
                    tool_started=('TOOL_UNKNOWN','TOOL_UNKNOWN',0),tool_returned=('TOOL_UNKNOWN','TOOL_UNKNOWN',1),
                    tool_result=('TOOLS_PENDING','FAILED',1),complete=('COMPLETED','COMPLETED',2))
    assert recovery['tasks'].keys() == expected.keys()
    for key, value in recovery['tasks'].items():
        assert (value['before'],value['after'],value['prior_reads']) == expected[key]
        assert value['additional_reads'] == value['requests'] == 0
        assert value['actions'] == (['abandon'] if value['before'] == 'TOOL_UNKNOWN' else [])
    for path, count in [('task-tests.log',24),('migration.log',4)]:
        log = (HERE/path).read_text()
        assert f'Ran {count} tests' in log and log.strip().endswith('OK')
    print('PASS serial authority, six previous batch states, four normal transitions and 28 Thor task tests')


if __name__ == '__main__':
    check_clients()
    check_tasks()
