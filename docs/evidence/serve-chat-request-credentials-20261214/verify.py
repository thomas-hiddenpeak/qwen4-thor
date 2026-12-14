"""Check credential admission, read-only recovery and the explicit runtime upgrade."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent / 'serve-inference-contract-release-20261214'
sys.path.insert(0, str(ROOT))
from tools.project_tasks import engine, migration, store


def read(path):
    return json.loads((HERE / path).read_bytes())


def replay(script):
    return json.loads(subprocess.check_output(
        [sys.executable, '-IB', HERE / script, ROOT / 'tools/examples'], cwd=ROOT, timeout=18))


def wire():
    host = read('thor.json')
    assert host['registered_revision'] == read(ISSUED / 'issued.json')['publication']['publication_revision'] == 782
    assert host['model_starts'] == host['actual_tool_retries'] == host['live_cancellations'] == 0
    # Source identity is frozen before the client changed. The compiled server
    # and active native parser did not change during this client-only check.
    packages = read(ISSUED / 'registration/packages.json')
    for role in ('primary', 'fallback'):
        package, info = packages[role], host['registered_clients'][role]
        assert info['package'] == package['manifest_sha256']
        assert len(info['clients']) == 4
        assert all(package['client_files'][p] == h for p, h in info['clients'].items())
    assert host['arch'] == 'aarch64' and 'Thor' in host['model']
    assert all(sha256((ROOT / k).read_bytes()).hexdigest() == v for k, v in host['after'].items())
    assert sorted(k for k, v in host['before'].items() if v != host['after'][k]) == [
        'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs', 'tools/examples/tool_recovery.py']
    expected = read('candidate.json')
    assert replay('replay.py') == expected
    for mode in ('json', 'stream'):
        assert expected[mode+'_absent'] == expected[mode+'_pair'] == ['42', 1]
        for name in ['id_only', 'token_only', 'both_null',
                     *['id_'+str(i) for i in range(13)], *['token_'+str(i) for i in range(10)]]:
            assert expected[mode+'_'+name] == ['invalid', 0]
    assert len(expected) == 58
    assert expected['python.sse'] == expected['node.sse'] == ['explicit_cancel', 1]
    old = read('original.json')
    assert old == read('primary.json') == read('fallback.json')
    assert old.keys() == expected.keys() and all(n == 1 for _, n in old.values())
    assert sum(v[0] == '42' for v in old.values()) == 28
    for version in ('6.34.0', '7.47.0'):
        item = read('node-'+version+'.json')
        assert item['version'] == version
        rows = item['results']
        assert rows['candidate'] == expected
        before = rows['original']
        assert before == rows['primary'] == rows['fallback']
        assert before.keys() == expected.keys() and all(n == 1 for _, n in before.values())
        assert sum(v[0] == '42' for v in before.values()) == 38
    blocked = dict(state='RECORDS_INVALID', exposed=0)
    pending = dict(state='TOOLS_PENDING', exposed=1)
    bad = ('over', 'space', 'slash', 'unicode', 'auto', 'legacy_auto')
    assert read('recovery-old.json') == dict.fromkeys((*bad, 'valid', 'max'), pending)
    assert read('recovery-new.json') == replay('recover.py') == {
        **dict.fromkeys(bad, blocked), 'valid': pending, 'max': pending}
    for suite, count in [('node6', 98), ('node7', 98), ('bridge', 15),
                         ('python', 86), ('history', 36), ('receipts', 21)]:
        log = gzip.decompress((HERE / (suite+'.log.gz')).read_bytes()).decode()
        if suite.startswith('node'):
            assert f'# pass {count}' in log and '# fail 0' in log and '# skipped 0' in log
        else:
            assert f'Ran {count} tests' in log and log.strip().endswith('OK')


def distribution():
    previous = read('../serve-task-headroom-20261214/plan.json')
    plan = read('plan.json')
    previous['source_commit'] = plan['source_commit']
    for role in ('primary', 'fallback'):
        files = previous['roles'][role]['files']
        assert len(files) == 203 and len(plan['roles'][role]['changes']) == 19
        for key in ('tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs'):
            name = 'engine/clients/' + key
            assert files[name] == read('thor.json')['before'][key]
            files[name] = read('thor.json')['after'][key]
    assert plan == previous


def tasks():
    base = (HERE / 'base.txt').read_text().strip()
    log = read('upgrade.json')
    prior, = [r for r in read(ROOT / migration.REGISTRY)['releases'] if r.get('source_commit') == base]
    archive = HERE / 'source-history.tar.gz'
    assert prior['archive_sha256'] == log['archive_sha256'] == sha256(archive.read_bytes()).hexdigest()
    assert prior['evidence'] == str(archive.relative_to(ROOT)) and log['commit'] == base
    with tarfile.open(archive) as saved:
        files = {item.name.removeprefix('pr596/source/'): sha256(saved.extractfile(item).read()).hexdigest()
                 for item in saved if item.isfile()}
    assert files == prior['runtime_sources'] and len(files) == 18
    assert store.digest(files) == log['source_digest'] == read(
        HERE.parent / 'serve-chat-stream-projection-20261214/upgrade.json')['reader_digest']
    now = engine.sources()
    assert store.digest(now) == log['reader_digest']
    assert sorted(k for k in now if files[k] != now[k]) == log['affected'] == [
        'tools/examples/chat_client.py', 'tools/examples/tool_recovery.py', migration.REGISTRY]
    check = log['checked']
    assert check['verified_snapshot'] and check['altered_source'] == 'runtime_unsupported'
    assert check['repeated_tool_reads'] == 0 and check['explicit_known_result_model_calls'] == 1
    assert {v['before'] for v in check['tasks'].values()} == {
        'COMPLETED', 'TOOLS_PENDING', 'REQUEST_UNKNOWN', 'TOOL_UNKNOWN'}
    for key, value in check['tasks'].items():
        assert value['before'] == value['after'] == log['states'][key]['state']
        assert not log['states'][key]['automatic_retry']
    assert re.search(r'Ran 4 tests in [^\n]+s\n\nOK\s*$', (HERE / 'tasks.log').read_text())


if __name__ == '__main__':
    wire()
    tasks()
    distribution()
    print('Verified 58 cases per reader, eight journal IDs and four explicit upgrades.')
