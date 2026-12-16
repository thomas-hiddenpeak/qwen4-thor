"""Verify the tool-choice boundary, the real tool round trip and the GPU lease offline."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OLD = HERE.parent / 'serve-storage-guard-release-20261216'
PRIOR = HERE.parent / 'serve-program-inline-files-20261216'
sys.path[:0] = [str(HERE), str(ROOT)]
import business
import choice_cases
from tools.evalscope.nvml_process_query import verify_lease_samples


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def builds(native, evidence):
    assert evidence['base'] == (HERE/'base.txt').read_text().strip()
    parent = read(PRIOR/'native.json')
    prior = read(PRIOR/'sources.json.gz')
    sources = read(HERE/'sources.json.gz')
    assert len(sources) == native['sources'] == 1152
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == native['source_manifest']
    changes = {'src/server/responses_file_search_execution.cpp'}
    assert set(native['changed']) == set(parent['changed']) | changes
    assert {k for k in sources if sources[k] != prior[k]} == changes
    for name, (before, after) in native['changed'].items():
        assert before != after == sources[name] == digest(ROOT/name)
        assert (parent['changed'][name] == [before, after] if name not in changes else before == prior[name])
    assert native['prior_server'] == read(OLD/'primary-linked.json')['libraries']['libq4t_server.a']
    assert evidence['deps']['checked'] == 631
    assert len(native['objects']) == 47 and set(evidence['deps']['source']) == set(native['objects'])
    assert len(native['reused']) == 39
    for name, value in native['reused'].items():
        assert value == native['objects'][name] == parent['objects'][name]
    for label, ref in [('before', parent), ('after', native)]:
        test = evidence['builds'][label]
        assert test['inputs'] == 1152 and test['source_manifest'] == ref['source_manifest']
        assert test['linked']['libq4t_server.a'] == ref['server']
        for name, value in test['test_sources'].items():
            base = HERE if name == 'probe.cpp' else ROOT/('tests' if name.endswith('_test.cpp') else 'src/server')
            assert value == digest(base/name)
    logs = evidence['logs']
    assert logs['before.status'].strip() == '1'
    case = 'responses_program_api_forced_choice_keeps_its_scope_after_execution'
    assert '[FAIL] '+case in logs['before.log'] and '[PASS] '+case in logs['after.log']
    suite = logs['selected.txt'].splitlines()
    lines = logs['after.log'].splitlines()
    assert len(set(suite)) == 13 and sorted(row[7:] for row in lines if row.startswith('[PASS] ')) == sorted(suite)
    assert lines[-1] == '13 tests, 13 passed, 0 failed, 0 skipped'
    assert logs['with-shell.log'].splitlines() == ['[PASS] responses_program_hosted_shell_parallel_calls_and_budget',
                                                  '1 tests, 1 passed, 0 failed, 0 skipped']
    def observations(file):
        return [line for line in logs[file].splitlines() if line.startswith('choice=')]
    old, new = observations('before.log'), observations('after.log')
    assert len(old) == len(new) == 8 and old[2:] == new[2:]
    for i in range(2):
        prefix = 'choice={"type":"programmatic_tool_calling"} limit='+str(i+1)
        assert old[i] == prefix+' direct=1 rendered=1 active=1'
        assert new[i] == prefix+' direct=0 rendered=0 active='+str(i)
    assert all(' direct=1 rendered=1 ' in line for line in new[2:])
    inventory = json.loads(logs['inventory.log'])
    assert inventory['inventory_current'] and inventory['mutation_checks'] == 41 and not inventory['errors']
    assert logs['semantics.log'].strip() == 'PASS'


def device(native, evidence):
    pkg = read(OLD/'registration/packages.json')['primary']
    plan, result = [read(HERE/name) for name in ('plan.json', 'result.json')]
    assert plan['previous'] == digest(OLD/'issued.json')
    assert plan['source'] == digest(business.SOURCE)
    assert plan['driver'] == digest(HERE/'run_thor.py') and plan['actor'] == digest(HERE/'business.py')
    assert plan['target'] == pkg['manifest_sha256'] and len(plan['protected']) == 20
    assert plan['protocol'] == native['protocol'] and plan['binary'] == native['engine']
    assert native['prior'] == pkg['binary'] != native['engine']
    assert native['prior_protocol'] == pkg['protocol'] != native['protocol']
    assert plan['limits'] == dict(model_starts=1, transient_stops=0, public_calls=5,
                                  generation_submissions=2, seconds=480)
    assert result['status'] == 'PASS' and result['exit'] == 0 and result['ports_released']
    assert result['protected_unchanged'] and result['model_starts'] == 1 and result['model_restarts'] == 0
    assert result['public_calls'] == 5 and result['model_requests'] == 2 and result['profile'] == 'light'
    host, events = evidence['host'], evidence['events']
    assert host['arch'] == 'aarch64' and 'Thor' in host['model'] and host['revision'] == 792
    assert host['registered_state'] == 'STOPPED' and host['no_active_test_processes']
    assert host['credentials_removed'] and host['lease_released']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == 'COMPLETED'
    assert events[-1]['monotonic'] - events[0]['monotonic'] == host['seconds'] < 480
    assert all(not e['conflicts'] for e in events if e['event'] == 'monitor')
    lease = read(HERE/'lease.json')
    samples = [json.loads(row) for row in gzip.decompress((HERE/'samples.jsonl.gz').read_bytes()).splitlines()]
    verify_lease_samples(lease, samples)
    assert lease['lease_inherited_by_child'] and lease['nvml_session']['worker_reaped']
    assert len(samples) == 52 and {p for row in samples for p in row['pids']} == {result['pid']}
    assert len(evidence['final']) == 3 and all('released=1 outcome=success reason=completed' in row
                                               for row in evidence['final'][:2])
    assert '0 in-flight remaining' in evidence['final'][-1]
    caps = read(HERE/'capabilities.json')
    assert caps['engine'] == native['engine'] and caps['protocol'] == native['protocol']
    assert caps['program']['program_state_versions'] == [1, 2]
    assert caps['program']['inline_file_output'] == 'data_url' and caps['program']['max_vm_output_bytes'] == 1048576


def roundtrip():
    wire = read(HERE/'http.json.gz')
    assert set(wire) == {'dispatch', 'answer', 'saved', 'foreign'}
    assert all(wire[k]['status'] == 200 for k in ('dispatch', 'answer', 'saved'))
    assert wire['foreign']['path'] == wire['saved']['path'] and wire['saved']['tenant'] == 'alpha'
    report = business.check(wire, business.record())
    assert report == read(HERE/'report.json') and report['answer'] == report['expected'] == {'revision':792}
    assert report['events'] == 18 and report['children'] == 1 and report['direct_calls'] == 0


def clients(evidence):
    package = read(HERE/'readback.json')
    previous = read(HERE.parent/'serve-program-media-reader-20261216/readback.json')
    assert package['previous_archive_sha256'] == previous['final_archive_sha256']
    assert len(package['files']) == 8 and set(package['files']) == set(previous['files'])
    assert set(package['changed']) == {'tools/serve_responses/stream_client.' + ext for ext in ('py','mjs')}
    for name, value in package['files'].items():
        assert digest(ROOT/name) == value
        assert (value != previous['files'][name]) == (name in package['changed'])
    logs = evidence['logs']
    assert logs['package.log'].strip() == package['final_archive_sha256']+' 8'
    assert logs['check-01.py.log'].count(' ... ok\n') == 161 and logs['check-01.py.log'].rstrip().endswith('OK')
    assert {'# pass 152','# fail 0','# skipped 0','# cancelled 0'} <= set(logs['check-01.mjs.log'].splitlines())
    assert 'cursor.sequence_number < ' in logs['cursor-initial.log']
    rows = choice_cases.cases()
    expected = {k:r['valid'] for k,r in rows.items()}
    assert len(expected)==72 and sum(expected.values())==33
    assert all(not expected['program-'+k] and expected['mixed-'+k] and expected['auto-'+k]
               for k in ('get','full','suffix','lookup'))
    assert all(expected['native-resume-'+str(n)] for n in range(17))
    results = evidence['sdk']
    sdks = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    assert all(set(r)==sdks for r in results.values())
    assert results['media']==read(PRIOR/'sdk.json')
    for lang in sdks:
        assert results['before'][lang]==dict.fromkeys(expected,True)
        assert results['current'][lang]==expected
        assert results['lookup-control'][lang]==dict.fromkeys(['program-lookup','auto-lookup','mixed-lookup'],True)
    assert sum(1+int(r['lookup'] is not None) for r in rows.values())==76


if __name__ == '__main__':
    native = read(HERE/'native.json')
    evidence = read(HERE/'checks.json.gz')
    builds(native, evidence)
    device(native, evidence)
    roundtrip()
    clients(evidence)
    print('PASS 13 native cases, Thor revision 792, 313 client tests, 198 accepted, 234 rejected, 156 preserved.')
