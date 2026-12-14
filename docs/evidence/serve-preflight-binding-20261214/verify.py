"""Replay the three native replies and check the explicit task upgrade evidence."""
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
PLANS = HERE.parent / 'serve-preflight-plans-20261214'
sys.path.insert(0, str(ROOT))
from tools.project_tasks import engine, migration, store


def read(path):
    return json.loads((HERE / path).read_bytes())


def wire():
    originals = []
    for name, indices in [('audio', [0, 1]), ('combined', [0])]:
        path = PLANS / (name + '-http.json.gz')
        rows = json.loads(gzip.decompress(path.read_bytes()))
        for index in indices:
            row = rows[index]
            assert row['status'] == 200 and row['path'] == '/chat/preflight'
            assert sha256(row['response'].encode()).hexdigest() == row['response_sha256']
            originals.append(json.loads(row['response']))
    assert [item.get('audio', {}).get('parts') for item in originals] == [1, 2, None]
    assert originals[-1]['file_preparation']['model_steps'] == 0
    assert originals[1]['requested_model'] == originals[2]['requested_model'] == 'project/voice'
    old, new = read('original.json'), read('candidate.json')
    assert old.keys() == new.keys() and len(old) == 31
    run = subprocess.check_output([sys.executable, '-IB', HERE / 'capture.py',
                                   ROOT / 'tools/examples', PLANS], timeout=25)
    assert json.loads(run) == new
    good = {'single', 'pair', 'pdf'}
    for key, value in new.items():
        case, edit = key.split('/')
        assert (value == 'accepted') == (case in good)
        assert value == new[case + '/none']
        if edit == 'none':
            assert old[key] == value
    assert sum(v == 'accepted' for v in new.values()) == 14
    assert sum(v == 'accepted' and old[k] != v for k, v in new.items()) == 10
    assert sum(v != 'accepted' and old[k] == 'accepted' for k, v in new.items()) == 8
    host = read('thor.json')
    assert host['registered_revision'] == read(ISSUED / 'issued.json')['publication']['publication_revision'] == 782
    assert host['model_starts'] == host['actual_tool_retries'] == 0
    packages = read(ISSUED / 'registration/packages.json')
    for role in ('primary', 'fallback'):
        recorded = host['registered_clients'][role]
        assert recorded['package'] == packages[role]['manifest_sha256']
        assert recorded['client'] == packages[role]['client_files']['tools/examples/chat_client.py']
        assert recorded['results'] == role + '.json' and read(recorded['results']) == old


def tasks():
    base = (HERE / 'base.txt').read_text().strip()
    log = read('upgrade.json')
    prior, = [r for r in read(ROOT / migration.REGISTRY)['releases'] if r.get('source_commit') == base]
    archive = HERE / 'source-history.tar.gz'
    assert prior['archive_sha256'] == log['archive_sha256'] == sha256(archive.read_bytes()).hexdigest()
    assert prior['evidence'] == str(archive.relative_to(ROOT)) and log['commit'] == base
    with tarfile.open(archive) as saved:
        files = {item.name.removeprefix('pr568/source/'): sha256(saved.extractfile(item).read()).hexdigest()
                 for item in saved if item.isfile()}
    assert files == prior['runtime_sources'] and len(files) == 18
    assert store.digest(files) == log['source_digest'] == read(
        HERE.parent / 'serve-legacy-parallel-20261214/upgrade.json')['reader_digest']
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
    print('Verified 31 preflight cases per reader, both installed clients and four explicit task upgrades.')
