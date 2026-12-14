"""Check Chat logprobs binding, read-only recovery and the explicit runtime upgrade."""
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
        assert len(info['clients']) == 13
        assert all(package['client_files'][p] == h for p, h in info['clients'].items())
    assert host['arch'] == 'aarch64' and 'Thor' in host['model']
    assert all(sha256((ROOT / k).read_bytes()).hexdigest() == v for k, v in host['after'].items())
    assert sorted(k for k, v in host['before'].items() if v != host['after'][k]) == [
        'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs',
        'tools/examples/tool_recovery.py', 'tools/project_tasks/engine.py']
    expected = read('candidate.json')
    assert replay('replay.py') == expected
    changes = read('semantics.json')
    pins = read(ROOT / 'docs/serve-input-semantics-v1.json')['sources_sha256']
    assert sorted(changes) == ['tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs']
    for path, (old, new) in changes.items():
        assert old == host['before'][path] and new == pins[path] == host['after'][path]
    inventory = read('inventory.json')
    assert inventory['inventory_current'] and not inventory['errors']
    old = read('original.json')
    assert old == read('primary.json') == read('fallback.json')
    valid = {'sampled-json', 'sampled-sse', 'strict', 'tool', 'tool-final',
             'bias', 'default', 'greedy-after-cancel'}
    assert len(expected) == 50 and valid < expected.keys() == old.keys()
    assert old == dict.fromkeys(expected, ['ok', 1])
    assert all(v == ['ok' if k in valid else 'invalid', 1] for k, v in expected.items())
    for version in ('6.34.0', '7.47.0'):
        item = read('node-'+version+'.json')
        assert item['version'] == version
        rows = item['results']
        assert rows['candidate'] == expected
        assert rows['original'] == rows['primary'] == rows['fallback'] == old
    blocked = dict(state='RECORDS_INVALID', exposed=0)
    pending = dict(state='TOOLS_PENDING', exposed=1)
    bad = ('missing', 'unrequested', 'wrong-lane', 'empty', 'excess', 'bad-option')
    assert read('recovery-old.json') == dict.fromkeys((*bad, 'tool-only', 'with-text'), pending)
    assert read('recovery-new.json') == replay('recover.py') == {
        **dict.fromkeys(bad, blocked), 'tool-only': pending, 'with-text': pending}
    for suite in ('node6', 'node7'):
        first = gzip.decompress((HERE / (suite+'-initial.log.gz')).read_bytes()).decode()
        assert '# fail 1' in first and 'unexpected Chat logprobs' in first
        assert 'not ok 33 - refusal JSON and streaming SDK preserve history and actual probabilities' in first
    for suite, count in [('node6', 102), ('node7', 102), ('bridge', 16), ('project', 26),
                         ('python', 90), ('history', 38), ('receipts', 22)]:
        log = gzip.decompress((HERE / (suite+'.log.gz')).read_bytes()).decode()
        if suite.startswith('node'):
            assert f'# pass {count}' in log and '# fail 0' in log and '# skipped 0' in log
        else:
            assert f'Ran {count} tests' in log and log.strip().endswith('OK')


def distribution():
    previous = read('../serve-chat-audio-binding-20261215/plan.json')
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
        files = {item.name.removeprefix('pr605/source/'): sha256(saved.extractfile(item).read()).hexdigest()
                 for item in saved if item.isfile()}
    assert files == prior['runtime_sources'] and len(files) == 18
    assert store.digest(files) == log['source_digest'] == read(
        HERE.parent / 'serve-chat-audio-binding-20261215/upgrade.json')['reader_digest']
    now = engine.sources()
    assert store.digest(now) == log['reader_digest']
    assert sorted(k for k in now if files[k] != now[k]) == log['affected'] == [
        'tools/examples/chat_client.py', 'tools/examples/tool_recovery.py', migration.REGISTRY, 'tools/project_tasks/engine.py']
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
    print('Verified eight original and 42 altered probability replies per reader, eight journals and four explicit upgrades.')
