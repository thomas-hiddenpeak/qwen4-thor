"""Check request counts, per-candidate transitions and the task source handoff."""
import json
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
import playback
from tools.project_tasks import engine, migration, store


def read(path):
    return json.loads(path.read_bytes())


def check_replies():
    raw = playback.run()
    assert raw == read(HERE/'playback.json')
    assert len({c['history_sha256'] for c in raw['strict']['candidates']}) == 2
    prior = read(HERE/'before.json')['results']
    current = read(HERE/'after.json')
    actual = subprocess.check_output([sys.executable, '-IB', HERE/'compare.py', ROOT],
                                     cwd=ROOT, timeout=20)
    assert json.loads(actual) == current
    result = current['results']
    assert len(prior) == len(result) == 8
    for k in ['2/1', '1/2', '0/1', 'False/1', 'True/1']:
        assert result[k] == dict(client='rejected', inspected='RECORDS_INVALID', pending=0)
    for k in ['1/1', 'None/1']:
        assert result[k] == prior[k] == dict(client='Completion', inspected='TOOLS_PENDING', pending=1)
    assert prior['2/1']['pending'] == 1 and prior['2/1']['client'] == 'rejected'
    assert 'finish_reason' in prior['2/2']['inspected']
    assert result['2/2'] == dict(client='MultiCompletion', inspected='CHOICE_REQUIRED', pending=0)
    installed = read(HERE.parent/'serve-inference-contract-release-20261214/registration/packaged-readers.json')
    for role in ['primary','fallback']:
        data = read(HERE/(role+'.json'))
        assert data['sources'] == {'chat_client.py': installed['clients']['tools/examples/chat_client.py']}
        assert data['results'] == {k:dict(client=v['client']) for k,v in prior.items()}
    print('PASS eight count cases, two installed clients, six explicit choices on three archived wires')


def check_upgrade():
    device = read(HERE/'thor.json')
    assert device['gpu_starts'] == device['tool_dispatches'] == 0
    row, = [v for v in read(ROOT/migration.REGISTRY)['releases']
            if v.get('source_commit') == device['prior']]
    upgrade = read(HERE/'upgrade.json')
    archive = HERE/'source-history.tar.gz'
    assert row['archive_sha256'] == upgrade['archive_sha256'] == sha256(archive.read_bytes()).hexdigest()
    assert row['evidence'] == str(archive.relative_to(ROOT)) and upgrade['commit'] == device['prior']
    before = row['runtime_sources']
    now = engine.sources()
    assert store.digest(now) == upgrade['reader_digest']
    previous = read(HERE.parent/'serve-chat-selection-20261214/upgrade.json')
    assert store.digest(before) == upgrade['source_digest'] == previous['reader_digest']
    assert sorted(p for p in now if before[p] != now[p]) == upgrade['affected'] == [
        'tools/examples/chat_client.py', 'tools/examples/tool_recovery.py', migration.REGISTRY]
    for name, source in [('before', before), ('after', now)]:
        assert read(HERE/(name+'.json'))['sources'] == {
            key:source['tools/examples/'+key] for key in ('chat_client.py','tool_recovery.py')}
    check = upgrade['checked']
    assert check['verified_snapshot'] and check['altered_source'] == 'runtime_unsupported'
    assert check['repeated_tool_reads'] == 0 and check['explicit_known_result_model_calls'] == 1
    assert {v['before'] for v in check['tasks'].values()} == {
        'COMPLETED', 'TOOLS_PENDING', 'REQUEST_UNKNOWN', 'TOOL_UNKNOWN'}
    assert all(v['before'] == v['after'] for v in check['tasks'].values())
    for name, count in [('cases', 9), ('adjacent', 14)]:
        log = (HERE/(name+'.log.txt')).read_text()
        assert f'Ran {count} tests' in log and log.strip().endswith('OK')
    print('PASS four historical task upgrades and no repeated tool reads')


if __name__ == '__main__':
    check_replies()
    check_upgrade()
