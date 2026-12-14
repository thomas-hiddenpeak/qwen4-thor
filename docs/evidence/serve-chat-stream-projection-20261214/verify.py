"""Verify stream modes, original errors, journal projection and explicit task migration."""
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
    matrix = (HERE.parent / 'serve-chat-null-contract-20261213/matrix.csv').read_text().splitlines()
    assert 'stream,True,True,True,True,,True,true' in matrix
    assert 'stream_options,True,True,True,True,,True,' in matrix
    for role in ('primary', 'fallback'):
        package, info = packages[role], host['registered_clients'][role]
        assert info['package'] == package['manifest_sha256']
        assert len(info['clients']) == 4
        assert all(package['client_files'][p] == h for p, h in info['clients'].items())
    expected = {mode+'_'+option: ['42', 1] for mode in ('omitted', 'null', 'false')
                for option in ('default', 'null')}
    expected.update({'final.wire': ['42', 1], 'python.sse': ['explicit_cancel', 1],
                     'node.sse': ['explicit_cancel', 1]})
    invalid = [mode+'_'+option for mode in ('omitted', 'null', 'false')
               for option in ('empty', 'usage')]
    invalid += [f'mode_{i}' for i in range(6)] + ['parse_null', 'parse_1', 'non_array']
    expected.update({key: ['invalid', 0] for key in invalid})
    assert len(expected) == 24 and replay('replay.py') == read('candidate.json') == expected
    old = read('original.json')
    assert old == read('primary.json') == read('fallback.json')
    assert {k for k in expected if old[k] != expected[k]} == {
        'null_default', 'null_null', 'omitted_empty', 'omitted_usage', 'false_empty', 'false_usage'}
    assert old['null_default'] == old['null_null'] == ['invalid', 0]
    for version in ('6.34.0', '7.47.0'):
        entry = read('node-' + version + '.json')
        assert entry['version'] == version
        rows = entry['results']
        assert rows['candidate'] == expected
        prior = rows['primary']
        assert prior == rows['original'] == rows['fallback']
        assert {k for k in expected if prior[k] != expected[k]} == set(invalid)
        assert all(prior[k][1] == 1 for k in invalid)
        failure = 'not_async_iterable' if version == '7.47.0' else 'invalid'
        assert {k for k in invalid if prior[k][0] == failure} == {
            'mode_1', 'mode_3', 'mode_4', 'mode_5'}
        assert sum(prior[k][0] == '42' for k in invalid) == 11
    pending = dict(state='TOOLS_PENDING', exposed=1)
    rejected = dict(state='RECORDS_INVALID', exposed=0)
    fields = ('null', 'empty', 'usage', 'obfuscation')
    assert read('recovery-old.json') == dict.fromkeys(fields, pending)
    assert replay('recover.py') == read('recovery-new.json') == {
        k: (pending if k == 'null' else rejected) for k in fields}


def tasks():
    base = (HERE / 'base.txt').read_text().strip()
    log = read('upgrade.json')
    prior, = [r for r in read(ROOT / migration.REGISTRY)['releases'] if r.get('source_commit') == base]
    archive = HERE / 'source-history.tar.gz'
    assert prior['archive_sha256'] == log['archive_sha256'] == sha256(archive.read_bytes()).hexdigest()
    assert prior['evidence'] == str(archive.relative_to(ROOT)) and log['commit'] == base
    with tarfile.open(archive) as saved:
        files = {item.name.removeprefix('pr573/source/'): sha256(saved.extractfile(item).read()).hexdigest()
                 for item in saved if item.isfile()}
    assert files == prior['runtime_sources'] and len(files) == 18
    assert store.digest(files) == log['source_digest'] == read(
        HERE.parent / 'serve-client-cancel-20261214/upgrade.json')['reader_digest']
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
    assert re.search(r'Ran 3 tests in [^\n]+s\n\nOK\s*$', (HERE / 'tasks.log').read_text())


if __name__ == '__main__':
    wire()
    tasks()
    print('Verified 24 cases per reader, four journal states and four explicit upgrades.')
