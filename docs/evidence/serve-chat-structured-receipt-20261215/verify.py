"""Check Chat structured object binding, read-only recovery and the explicit runtime upgrade."""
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
    changes = read('semantics.json')
    pins = read(ROOT / 'docs/serve-input-semantics-v1.json')['sources_sha256']
    assert sorted(changes) == ['tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs']
    for path, (old, new) in changes.items():
        assert old == host['before'][path] and new == pins[path] == host['after'][path]
    inventory = read('inventory.json')
    assert inventory['inventory_current'] and not inventory['errors']
    index = read('../serve-schema-v2-20261108/index.json')['files']
    origins = read('origins.json')
    assert len(origins) == 8
    for local, name in origins.items():
        if local.endswith('.wire'):
            raw = gzip.decompress((HERE / (local + '.gz')).read_bytes())
            assert sha256(raw).hexdigest() == index[name]['sha256']
        else:
            assert name in index and read(local)['cancel_token'] == 'a' * 64
    fixtures = json.loads(subprocess.check_output([sys.executable, '-IB', HERE / 'replay.py',
        ROOT / 'tools/examples', '--fixtures'], cwd=ROOT, timeout=18))
    expected = {r['label']:[r['expected'],1] for r in fixtures}
    assert len(fixtures) == len(expected) == 47
    assert sum(v[0]=='invalid' for v in expected.values()) == 33
    assert sum(v[0]=='ok' for v in expected.values()) == 13
    assert expected['truncated'] == ['structured_output_incomplete',1]
    assert expected == read('candidate.json') == replay('replay.py')
    old = dict.fromkeys(expected, ['ok',1])
    old['truncated'] = expected['truncated']
    assert old == read('original.json') == read('primary.json') == read('fallback.json')
    initial = read('node-7-initial.json')['results']['original']
    assert {k for k,v in initial.items() if v!=old[k]} == {'features','truncated'}
    assert initial['features'] == initial['truncated'] == ['invalid',0]
    assert read('features.request.json')['response_format']['json_schema']['schema']['$ref'] == '#/$defs/result'
    for version in ('6.34.0','7.47.0'):
        item = read('node-'+version+'.json')
        assert item['version'] == version
        assert item['results'] == dict(original=old,primary=old,fallback=old,candidate=expected)
    old = read('recovery-old.json')
    candidate = read('recovery-new.json')
    assert candidate == replay('recover.py')
    assert len(old) == len(candidate) == 11 and old.keys() == candidate.keys()
    control = dict(object='FINAL_RESPONSE_SAVED', refusal='FINAL_RESPONSE_SAVED',
                   clipped='LENGTH_LIMIT', **{'tool-only':'TOOLS_PENDING'})
    for name, state in control.items():
        assert old[name] == candidate[name] == dict(state=state,exposed=int(name=='tool-only'))
    for name in old.keys()-control.keys():
        assert candidate[name] == dict(state='RECORDS_INVALID',exposed=0)
        assert old[name]['state'] == {'bad-sibling':'TOOLS_PENDING',
            'bad-sibling-unselected':'CHOICE_REQUIRED'}.get(name,'FINAL_RESPONSE_SAVED')
    assert old['bad-sibling']['exposed'] == 1
    assert "ModuleNotFoundError: No module named 'tools'" in (HERE/'task-import.log').read_text()
    for suite, count in [('node6', 104), ('node7', 104), ('bridge', 16), ('project', 26),
                         ('python', 92), ('history', 39), ('receipts', 22)]:
        log = gzip.decompress((HERE / (suite+'.log.gz')).read_bytes()).decode()
        if suite.startswith('node'):
            assert f'# pass {count}' in log and '# fail 0' in log and '# skipped 0' in log
        else:
            assert f'Ran {count} tests' in log and log.strip().endswith('OK')


def distribution():
    previous = read('../serve-chat-logprobs-binding-20261215/plan.json')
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
        files = {item.name.removeprefix('pr611/source/'): sha256(saved.extractfile(item).read()).hexdigest()
                 for item in saved if item.isfile()}
    assert files == prior['runtime_sources'] and len(files) == 18
    assert store.digest(files) == log['source_digest'] == read(
        HERE.parent / 'serve-chat-logprobs-binding-20261215/upgrade.json')['reader_digest']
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
    print('Verified structured Chat across 47 cases per reader, 11 journals and four explicit upgrades.')
