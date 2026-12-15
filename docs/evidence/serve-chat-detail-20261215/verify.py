"""Check the recorded readers, replay the current sources and reopen four prior task states."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REG = HERE.parent / 'serve-guardian-readers-20261215/registration'
sys.path.insert(0, str(HERE))
from replay import cases


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def check_package():
    host = read(HERE / 'thor.json')
    assert host['registered_revision'] == 788 and not host['live_requests'] and not host['model_starts']
    assert not host['original_stores_modified'] and host['private_stores']
    for role, row in read(REG / 'packages.json').items():
        assert host['packages'][role] == row['manifest_sha256'] and len(host['shipped']) == 4
        assert all(row['client_files'][k] == v for k, v in host['shipped'].items())
    assert len(host['standalone']) == 8 and all(sha(ROOT / k) == v for k, v in host['standalone'].items())
    assert host['archive'] == '6191ddec9634bedb4781662bbb8f2df0130dde53ac1148831338dbce6ab6c139'
    semantic = read(ROOT / 'docs/serve-input-semantics-v1.json')['sources_sha256']
    assert all(semantic[k] == host['standalone'][k] for k in host['shipped'] if k in semantic)
    surface = read(HERE / 'counts.json')
    assert surface['reference'] == read(REG / 'method-surface.json')['official_method_sources']['official']
    assert set(surface['required']) == {'prompt_tokens', 'completion_tokens', 'total_tokens'}
    usage = read(ROOT / 'docs/serve-transport-v1.schema.json')['$defs']['usage']['properties']
    for field, detail in surface['projection'].items():
        assert usage[field]['type'] == detail['type']
        assert all(value == 'integer' for value in detail['children'].values())


def check_clients():
    rows = cases()
    assert len(rows) == 56 and sum(v['valid'] for v in rows.values()) == 18
    results = json.loads(gzip.decompress((HERE / 'results.json.gz').read_bytes()))
    for version, outcomes in results.items():
        for name, row in rows.items():
            role, action, mutation = name.split('/')
            wire = row['wire']
            resource = json.loads(wire.split('data: ')[-2] if row['stream'] else wire)
            finish = 'tool_calls' if action == 'request_tool' else 'stop'
            for language in ('python', 'node'):
                legacy_rejected = mutation in (('prompt_null',) if language == 'python'
                                                else ('rounded', 'unsafe_total'))
                rejected = legacy_rejected if version == 'old' else not row['valid']
                expected = 'rejected' if rejected else [finish, resource['usage']]
                assert outcomes[language][name] == expected, (version, name, language)
                if language == 'python' and action == 'request_tool':
                    state = ['RECORDS_INVALID', 0] if rejected else ['TOOLS_PENDING', 1]
                    assert outcomes['journal'][name] == state
        assert len(outcomes['journal']) == 20
    for key in ('python', 'journal'):
        run = [sys.executable, '-IB', HERE / 'replay.py', 'wire' if key == 'python' else key, ROOT / 'tools/examples']
        assert json.loads(subprocess.check_output(run)) == results['current'][key]
    node = subprocess.check_output(['node', HERE / 'replay.mjs', ROOT / 'tools/examples/js/chat_client.mjs'],
                                   input=json.dumps(rows).encode())
    assert json.loads(node) == results['current']['node']
    for name, count in dict(python=99, node6=108, node7=108, bridge=16, receipts=23, recovery=41,
                            migration=18).items():
        log = gzip.decompress((HERE / (name + '.log.gz')).read_bytes()).decode()
        if name.startswith('node'):
            assert f'# pass {count}\n# fail 0' in log and '# skipped 0' in log
        else:
            assert f'Ran {count} tests' in log and log.strip().endswith('OK')


def check_upgrade():
    log = read(HERE / 'upgrade.json')
    base = (HERE / 'base.txt').read_text().strip()
    registry = read(ROOT / 'tools/project_tasks/compatible_runtimes.json')
    entry, = [row for row in registry['releases'] if row.get('source_commit') == base]
    archive = HERE / 'source-history.tar.gz'
    assert entry['archive_sha256'] == sha(archive) and entry['evidence'] == archive.relative_to(ROOT).as_posix()
    with tarfile.open(archive) as tar:
        members = {m.name.removeprefix('pr664/source/'): sha256(tar.extractfile(m).read()).hexdigest()
                   for m in tar if m.isfile()}
    assert len(members) == 18 and members == entry['runtime_sources']
    assert log == json.loads(subprocess.check_output([sys.executable, '-IB', HERE / 'upgrade.py']))
    checked = log['checked']
    assert checked['verified_snapshot'] and checked['altered_source'] == 'runtime_unsupported'
    assert checked['repeated_tool_reads'] == 0 and checked['explicit_known_result_model_calls'] == 1
    assert {v['before'] for v in checked['tasks'].values()} == {
        'COMPLETED', 'TOOLS_PENDING', 'REQUEST_UNKNOWN', 'TOOL_UNKNOWN'}
    for key, pair in checked['tasks'].items():
        assert pair['before'] == pair['after'] == log['states'][key]['state']
        assert not log['states'][key]['automatic_retry']


if __name__ == '__main__':
    check_package()
    check_clients()
    check_upgrade()
    print('Verified 56 cases per reader, 20 tool journals and four task migrations.')
