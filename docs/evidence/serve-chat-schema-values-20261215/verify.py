"""Verify the submitted declarations, exact inputs, high-level outcomes and task migration."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent / 'serve-runtime-safety-release-20261215'
sys.path.insert(0, str(HERE))
from replay import cases, PRIOR


def read(path):
    return json.loads(path.read_bytes())


def replay(script, *args):
    return json.loads(subprocess.check_output(
        [sys.executable, '-IB', HERE / script, ROOT / 'tools/examples', *args], cwd=ROOT, timeout=30))


def check_readers():
    index = read(PRIOR.parent / 'serve-schema-v2-20261108/index.json')['files']
    for local, source in read(PRIOR / 'origins.json').items():
        if local.endswith('.wire'):
            data = gzip.decompress((PRIOR / (local + '.gz')).read_bytes())
            assert sha256(data).hexdigest() == index[source]['sha256']
    rows = list(cases())
    expected = {r['label']: [r['expected'], 1] for r in rows}
    assert len(rows) == len(expected) == 27 and list(expected.values()).count(['invalid', 1]) == 20
    assert replay('replay.py') == read(HERE / 'candidate.json') == expected
    history = replay('replay.py', '--previous')
    assert history == read(PRIOR / 'candidate.json') and len(history) == 47
    before = {key: ['ok', 1] for key in expected}
    for name in ('original', 'primary', 'fallback'):
        assert read(HERE / (name + '.json')) == before
    for version in ('6.34.0', '7.47.0'):
        saved = read(HERE / ('node-' + version + '.json'))
        assert saved['version'] == version
        assert saved['results'] == dict(original=before, primary=before, fallback=before, candidate=expected)

    old, now = (read(HERE / (tag + '-recovery.json')) for tag in ('original','candidate'))
    assert now == replay('recover.py') and now.keys() == old.keys()
    assert len(now) == 31
    bad = {k for k,v in expected.items() if v[0] == 'invalid'} | {'sibling_False_True','sibling_False_False'}
    assert sum(old[k][1] for k in bad) == 8
    for k, value in old.items():
        previous = ['TOOLS_PENDING', 1] if k.startswith('tool_') else ['FINAL_RESPONSE_SAVED', 0]
        if k.startswith('sibling_'):
            previous = ['TOOLS_PENDING', 1] if k.endswith('True') else ['CHOICE_REQUIRED', 0]
        assert value == previous
        assert now[k] == (['RECORDS_INVALID', 0] if k in bad else value)
    return len(history)


def check_install(history):
    host = read(HERE / 'thor.json')
    assert host['arch'] == 'aarch64' and 'Thor' in host['model']
    assert host['model_starts'] == host['live_requests'] == host['live_tool_dispatches'] == 0
    assert host['previous_cases_equal'] == dict(python=history, node6=history, node7=history)
    assert host['registered_revision'] == read(ISSUED / 'issued.json')['publication']['publication_revision'] == 784
    pins = read(ROOT / 'docs/serve-input-semantics-v1.json')['sources_sha256']
    for path, (old, new) in read(HERE / 'semantics.json').items():
        assert old == host['before'][path]
        assert new == pins[path] == host['after'][path] == sha256((ROOT / path).read_bytes()).hexdigest()
    current = read(HERE / 'plan.json')
    prior = read(HERE.parent / 'serve-response-schema-values-20261215/plan.json')
    prior['source_commit'] = current['source_commit']
    packages = read(ISSUED / 'registration/packages.json')
    for role in ['primary','fallback']:
        package = packages[role]
        seen = host['registered_clients'][role]
        assert seen['package'] == package['manifest_sha256']
        assert len(seen['clients']) == 13 and seen['clients'] == package['client_files']
        record = prior['roles'][role]
        assert len(record['files']) == 203 and len(record['changes']) == 2
        for key in ('tools/examples/chat_client.py','tools/examples/js/chat_client.mjs'):
            path = 'engine/clients/' + key
            assert record['files'][path] == host['before'][key] == seen['clients'][key]
            record['changes'][path] = host['before'][key]
            record['files'][path] = host['after'][key]
    assert prior == current


def check_migration():
    log = read(HERE / 'upgrade.json')
    base = (HERE / 'base.txt').read_text().strip()
    registry = read(ROOT / 'tools/project_tasks/compatible_runtimes.json')
    entry, = [v for v in registry['releases'] if v.get('source_commit') == base]
    archive = HERE / 'source-history.tar.gz'
    assert log['commit'] == base and entry['archive_sha256'] == sha256(archive.read_bytes()).hexdigest()
    assert entry['evidence'] == archive.relative_to(ROOT).as_posix()
    with tarfile.open(archive) as tar:
        files = {item.name.removeprefix('pr632/source/'):sha256(tar.extractfile(item).read()).hexdigest()
                 for item in tar if item.isfile()}
    assert len(files) == 18 and files == entry['runtime_sources']
    assert log == replay('upgrade.py')
    checked = log['checked']
    assert checked['verified_snapshot'] and checked['altered_source'] == 'runtime_unsupported'
    assert not checked['repeated_tool_reads'] and checked['explicit_known_result_model_calls'] == 1
    assert {v['before'] for v in checked['tasks'].values()} == {
        'COMPLETED','TOOLS_PENDING','REQUEST_UNKNOWN','TOOL_UNKNOWN'}
    for k, pair in checked['tasks'].items():
        assert pair['before'] == pair['after'] == log['states'][k]['state']
        assert not log['states'][k]['automatic_retry']


if __name__ == '__main__':
    check_install(check_readers())
    check_migration()
    inventory = read(HERE / 'inventory.json')
    assert inventory['inventory_current'] and not inventory['errors'] and inventory['mutation_checks'] == 41
    for suite,count in dict(python=95,history=40,project=26,receipts=22,bridge=16,node6=106,node7=106).items():
        text = gzip.decompress((HERE / (suite + '.log.gz')).read_bytes()).decode()
        if suite.startswith('node'):
            assert f'# pass {count}' in text and '# fail 0' in text and '# skipped 0' in text
        else:
            assert f'Ran {count} tests' in text and text.strip().endswith('OK')
    tasks = (HERE / 'tasks.log').read_text()
    assert 'Ran 4 tests' in tasks and tasks.strip().endswith('OK')
    print('Verified 27 Chat cases, 47 prior results, 31 journals, four migration states and both package plans.')
