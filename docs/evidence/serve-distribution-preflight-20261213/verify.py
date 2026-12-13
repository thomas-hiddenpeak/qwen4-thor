"""Check the captured package comparisons and independently derived native source identities."""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent / 'serve-integrated-recovery-release-20261213'
HEARTBEAT = HERE.parent / 'serve-response-idle-20261213'
ROLES = ('primary', 'fallback')
READERS = {'tools/serve_responses/' + name for name in
           ('compact_client.py', 'program_client.py', 'stream_client.d.mts')}
MANAGER = 'tools/serve_recovery/host_systemd.py'
UNIT = 'src/server/http_response.cpp'


def read(path):
    return json.loads(path.read_bytes())


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def protocol(inputs):
    return digest(''.join(f'{name}:{pin}\n' for name, pin in sorted(inputs.items())).encode())


def cmake_manifest(inputs):
    return (json.dumps(inputs, sort_keys=True, indent=2, separators=(',', ' : ')) + '\n').encode()


def main():
    publication = read(ISSUED / 'issued.json')['publication']
    packages = read(ISSUED / 'registration/packages.json')
    result = read(HERE / 'readback.json')
    plan = read(HERE / 'distribution-plan.json')
    native = read(HERE / 'native.json')
    protected = read(HEARTBEAT / 'result.json')['protected']
    assert publication['publication_revision'] == result['revision'] == plan['publication_revision'] == 776
    assert plan['source_commit'] == native['source_commit'] and result['desired'] == 'STOPPED'
    assert result['protected_before'] == result['protected_after'] == {
        path.removeprefix('service-native-state/'): pin for path, pin in protected.items()}
    assert len(protected) == publication['protected_files'] == 13 and result['model_starts'] == 0
    assert digest((HERE / 'distribution-plan.json').read_bytes()) == result['next_plan_sha256']
    original = copy.deepcopy(plan)
    original['source_commit'] = read(ISSUED / 'registration/source-reuse.json')['manager']
    scoring = native['retained_role_differences']
    assert set(scoring) == {'src/server/eval_model_grading.cpp', 'src/server/eval_model_grading.h',
                            'src/server/eval_runs.cpp'}
    primary_raw = gzip.decompress((HEARTBEAT / 'candidate-sources.json.gz').read_bytes())
    assert cmake_manifest(json.loads(primary_raw)) == primary_raw
    heartbeat = read(HEARTBEAT / 'native.json')
    assert digest(primary_raw) == heartbeat['manifest_sha256']
    for role in ROLES:
        row, obs = plan['roles'][role], native['roles'][role]
        pkg = packages[role]
        assert row['manifest'] == pkg['manifest_sha256'] == publication[role]
        expected = row['files']
        assert [sum(key.startswith(prefix) for key in expected) for prefix in
                ('source/', 'engine/source/', 'engine/clients/')] == [170, 20, 13]
        assert set(row['changes']) == {'engine/clients/' + n for n in READERS} | {'source/' + MANAGER}
        for path, pin in expected.items():
            name = path.removeprefix('engine/').split('/', 1)[1]
            assert digest((ROOT / name).read_bytes()) == pin, name
        old = original['roles'][role]
        old['files'].update(old['changes'])
        old['changes'] = {}
        assert {path.removeprefix('engine/clients/'): pin for path, pin in old['files'].items()
                if path.startswith('engine/clients/')} == pkg['client_files']
        steps = result['cli']
        plain = steps[role + '-schemas']
        assert steps[role + '-compatible-schemas'] == plain
        assert plain['exit'] == 0 and len(plain['result']['schemas']) == 11
        good = steps[role + '-issued']
        assert good['exit'] == 0 and good['result']['manifest'] == row['manifest']
        assert good['result']['schemas'] == plain['result']['schemas']
        dist = good['result']['distribution']
        assert dist == dict(role=role, predecessor=row['manifest'], source_commit=original['source_commit'],
                            members=len(expected), plan_sha256=result['original_plan_sha256'])
        bad = steps[role + '-new']
        assert bad['exit'] == 1 and bad['result'].endswith(', '.join(sorted(row['changes'])))
        assert steps[role + '-swapped']['exit'] == steps[role + '-wrong-plan-digest']['exit'] == 1
        assert 'does not descend' in steps[role + '-swapped']['result']
        assert 'differs from its recorded digest' in steps[role + '-wrong-plan-digest']['result']
        inputs = json.loads(primary_raw)
        for path, versions in scoring.items():
            assert inputs[path] == versions['primary'] != versions['fallback']
            inputs[path] = versions[role]
        assert len(inputs) == obs['inputs'] == 1151
        assert obs['native_delta'] == heartbeat['delta'] and inputs[UNIT] == heartbeat['delta'][UNIT]['after']
        assert obs['inventory'] == digest(cmake_manifest(inputs))
        assert obs['protocol'] == protocol(inputs)
        inputs[UNIT] = heartbeat['delta'][UNIT]['before']
        assert obs['registered_inventory'] == digest(cmake_manifest(inputs)) == pkg['shell']['source_manifest_sha256']
        assert obs['registered_protocol'] == protocol(inputs) == pkg['protocol']
        check = obs['program_preflight']
        assert check['manifest'] == row['manifest'] and check['registered_engine'] == pkg['binary']
        assert check['registered_protocol'] == pkg['protocol'] and check['candidate_protocol'] == obs['protocol']
        assert check['program_identity'] == 'changed' and obs['matching_schemas'] == 11
        assert set(check['registered_capacity_records']) == {'primary', 'light'}
        if role == 'primary':
            assert check['candidate_engine'] == heartbeat['candidate_engine']
            assert obs['prior_device_build'] == {'configured_options': 33, 'option_differences': {
                'Q4T_BUILD_TESTS': {'device_candidate': 'ON', 'release': 'OFF'}}}
        else:
            assert check['candidate_engine'] is None
        port, clean = obs['portable'], obs['shallow_restore']
        assert clean['shallow_commits_before'] == 1 and not clean['client_has_alternates'] and clean['checkout_offline']
        assert clean['native_inputs'] == port['restored_inputs'] == obs['inputs']
        assert clean['protocol'] == port['restored_protocol'] == obs['protocol']
        assert clean['restored_parent'] == port['registered_parent'] == obs['parent'] == pkg['native_source']
        assert clean['restored_source'] == port['head'] == obs['source'] and port['source_tree'] == obs['tree']
        assert digest((ROOT / obs['test']).read_bytes()) == port['restored_test_sha256']
        bundle = HERE / (role + '-source.bundle')
        raw = bundle.read_bytes()
        assert len(raw) == port['bundle_bytes'] and digest(raw) == port['bundle_sha256']
        headers = raw.split(b'\n\n', 1)[0].splitlines()
        assert [s.split()[0][1:].decode() for s in headers if s.startswith(b'-')] == [clean['advertised_main']]
        assert clean['advertised_main'] == port['prerequisite']
        heads = subprocess.check_output(['git', 'bundle', 'list-heads', str(bundle)], cwd=ROOT, text=True)
        assert heads.split() == [port['head'], port['ref']]
    assert native['roles']['primary']['protocol'] == heartbeat['candidate_protocol']
    assert native['roles']['primary']['protocol'] != native['roles']['fallback']['protocol']
    assert digest((json.dumps(original, indent=2) + '\n').encode()) == result['original_plan_sha256']
    assert b'nesting too deep' in gzip.decompress((HERE / 'initial-git.log.gz').read_bytes())
    log = (HERE / 'unittest.log').read_text()
    assert 'Ran 16 tests' in log and log.rstrip().endswith('OK')
    print('PASS: two authenticated package roles, four planned distribution changes and two mainline source restores')


if __name__ == '__main__':
    main()
