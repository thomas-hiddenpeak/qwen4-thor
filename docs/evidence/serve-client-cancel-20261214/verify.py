"""Validate the native cancel receipt and task reader upgrade. No remote requests."""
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


def wire():
    for name in ('serve-openapi-v1.json', 'serve-openapi-bundle-v1.json'):
        route = read(ROOT / 'docs' / name)['paths']['/v1/requests/cancel']['post']
        schema = route['responses']['202']['content']['application/json']['schema']
        assert schema['required'] == ['cancel_requested'] and schema['additionalProperties'] is False
        assert schema['properties']['cancel_requested']['const'] is True
    old, new = read('original.json'), read('candidate.json')
    assert len(old) == 16 and old.keys() == new.keys()
    assert sum(old[k] == 'accepted' and v == 'invalid' for k, v in new.items()) == 10
    assert new['unknown'] == old['unknown'] == 'remote'
    for k, result in new.items():
        if k != 'unknown':
            assert result == ('accepted' if k in ('accepted', 'parameters') else 'invalid')
    raw = subprocess.check_output([sys.executable, '-IB', HERE / 'replay.py', ROOT / 'tools/examples'],
                                  cwd=ROOT, timeout=15)
    assert json.loads(raw) == new
    for ver in ('6.34.0', '7.47.0'):
        row = read('node-' + ver + '.json')
        assert row['version'] == ver and row['packagedCancel'] == [False, False]
        assert row['results'] == new
    host = read('thor.json')
    assert host['registered_revision'] == read(ISSUED / 'issued.json')['publication']['publication_revision'] == 782
    assert host['model_starts'] == host['actual_tool_retries'] == 0
    packages = read(ISSUED / 'registration/packages.json')
    for role in ('primary', 'fallback'):
        recorded = host['registered_clients'][role]
        assert recorded['package'] == packages[role]['manifest_sha256']
        assert len(recorded['clients']) == 4 and read(role + '.json') == old
        assert all(packages[role]['client_files'][n] == h for n, h in recorded['clients'].items())


def tasks():
    base = (HERE / 'base.txt').read_text().strip()
    log = read('upgrade.json')
    prior, = [r for r in read(ROOT / migration.REGISTRY)['releases'] if r.get('source_commit') == base]
    archive = HERE / 'source-history.tar.gz'
    assert prior['archive_sha256'] == log['archive_sha256'] == sha256(archive.read_bytes()).hexdigest()
    assert prior['evidence'] == str(archive.relative_to(ROOT)) and log['commit'] == base
    with tarfile.open(archive) as saved:
        files = {item.name.removeprefix('pr571/source/'): sha256(saved.extractfile(item).read()).hexdigest()
                 for item in saved if item.isfile()}
    assert files == prior['runtime_sources'] and len(files) == 18
    assert store.digest(files) == log['source_digest'] == read(
        HERE.parent / 'serve-preflight-binding-20261214/upgrade.json')['reader_digest']
    now = engine.sources()
    assert store.digest(now) == log['reader_digest']
    assert sorted(k for k in now if files[k] != now[k]) == log['affected'] == [
        'tools/examples/chat_client.py', migration.REGISTRY]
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
    print('Verified 16 cases per reader, both installed client pairs and four explicit upgrades.')
