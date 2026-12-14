"""Check the observed reader decisions and source migration. No service or SDK needed."""
from base64 import b64decode
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from selection_cases import cases
from tools.project_tasks import engine, migration, store

PYTHON = 'tools/examples/chat_client.py'
JS = 'tools/examples/js/chat_client.mjs'


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def compare():
    rows, inputs = cases()
    assert len(inputs) == 34 and sum(t['expected'] for t in inputs.values()) == 12
    assert all(sha256(b64decode(r['response'])).hexdigest() == r['wire_sha256'] for r in rows.values())
    old = read(HERE.parent/'serve-chat-http-contract-20261214/thor.json')['candidate']
    packaged = read(HERE.parent/'serve-inference-contract-release-20261214/registration/packaged-readers.json')['clients']
    prior = read(HERE/'prior-py.json')['outcomes']
    expected = {k:prior[k] if item['expected'] else 'rejected' for k,item in inputs.items()}
    assert all(isinstance(data,list) or data == 'stop' for data in prior.values())
    assert sum(isinstance(prior[k],list) and v == 'rejected' for k,v in expected.items()) == 18
    assert sum(prior[k] == 'stop' and v == 'rejected' for k,v in expected.items()) == 4
    assert expected['json/actual'] == expected['stream/actual'] == ['read_project_record']
    actual = expected['migrate/actual']
    assert len(actual) == len(set(actual)) == 2
    assert expected['answer/actual'] == expected['both/actual'] == 'stop'
    for group, sdk in [('primary','node7'),('fallback','node6'),('prior','node7'),
                       ('current','node6'),('current','node7')]:
        for suffix, path in [('py',PYTHON),(sdk,JS)]:
            row = read(HERE/f'{group}-{suffix}.json')
            if path == JS:
                assert row['version'] == {'node6':'6.34.0','node7':'7.47.0'}[sdk]
            if group == 'current':
                assert row['reader'] == digest(ROOT/path) and row['outcomes'] == expected
            else:
                assert row['reader'] == (old if group == 'prior' else packaged)[path]
                assert row['outcomes'] == prior
    replay = subprocess.check_output([sys.executable,'-IB', HERE/'run_python.py', ROOT/'tools/examples'],
                                     cwd=ROOT,timeout=20)
    assert json.loads(replay) == read(HERE/'current-py.json')
    print('PASS 34 Chat request controls per reader. Blocked 18 tool plans and four missing calls.')


def recovery():
    machine = read(HERE/'thor.json')
    upgrade = read(HERE/'upgrade.json')
    prior, = [v for v in read(ROOT/migration.REGISTRY)['releases'] if v.get('source_commit') == machine['prior']]
    assert prior['archive_sha256'] == upgrade['archive_sha256'] == digest(HERE/'source-history.tar.gz')
    assert prior['evidence'] == str((HERE/'source-history.tar.gz').relative_to(ROOT))
    assert machine['gpu_starts'] == 0 and upgrade['commit'] == machine['prior']
    assert store.digest(prior['runtime_sources']) == upgrade['source_digest'] == machine['previous_source_binding']
    assert upgrade['source_digest'] == read(HERE.parent/'serve-legacy-migration-20261214/upgrade.json')['reader_digest']
    source = engine.sources()
    assert store.digest(source) == upgrade['reader_digest']
    assert sorted(k for k in source if prior['runtime_sources'][k] != source[k]) == upgrade['affected'] == [
        PYTHON,'tools/examples/tool_recovery.py',migration.REGISTRY]
    check = upgrade['checked']
    assert check['verified_snapshot'] and check['altered_source'] == 'runtime_unsupported'
    assert check['repeated_tool_reads'] == 0 and check['explicit_known_result_model_calls'] == 1
    assert {v['before'] for v in check['tasks'].values()} == {
        'COMPLETED','TOOLS_PENDING','REQUEST_UNKNOWN','TOOL_UNKNOWN'}
    assert all(v['before'] == v['after'] for v in check['tasks'].values())
    logs = json.loads(gzip.decompress((HERE/'host-tests.json.gz').read_bytes()))
    for name, count in [('js-6.log',13), ('js-terminal.log',1)]:
        assert f'# pass {count}\n' in logs[name] and '# fail 0\n' in logs[name]
    for name, count in [('recovery-recheck.log',2), ('py-terminal.log',1)]:
        assert f'Ran {count} test' in logs[name] and logs[name].strip().endswith('OK')
    print('PASS saved wire selection and four historical task source upgrades without repeat reads')


if __name__ == '__main__':
    compare()
    recovery()
