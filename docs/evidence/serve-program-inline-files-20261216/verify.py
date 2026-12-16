"""Verify the authenticated worker transition, the real tool round trip and the GPU lease offline."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OLD = HERE.parent / 'serve-storage-guard-release-20261216'
PRIOR = HERE.parent / 'serve-grammar-step-deadline-20261216'
sys.path[:0] = [str(HERE), str(ROOT)]
import business
import replay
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
    changes = {'src/server/' + n + '.cpp' for n in ('program_vm', 'responses_program',
               'responses_program_plan', 'chat_capabilities', 'schema_idna')}
    assert set(native['changed']) == set(parent['changed']) | changes
    assert {k for k in sources if sources[k] != prior[k]} == changes
    for name, (before, after) in native['changed'].items():
        assert before != after == sources[name] == digest(ROOT/name)
        assert (parent['changed'][name] == [before, after] if name not in changes else before == prior[name])
    assert native['prior_server'] == read(OLD/'primary-linked.json')['libraries']['libq4t_server.a']
    assert evidence['deps']['checked'] == 631
    assert len(native['objects']) == 47 and set(evidence['deps']['source']) == set(native['objects'])
    assert len(native['reused']) == 32
    for name, value in native['reused'].items():
        assert value == native['objects'][name] == parent['objects'][name]
    for name, item in evidence['builds'].items():
        issued = name == 'issued'
        assert item['linked']['libq4t_server.a'] == native['prior_server' if issued else 'server']
        assert item['source_manifest'] == (read(OLD/'primary-incremental.json') if issued else native)['source_manifest']
        assert item['previous'] == native['prior']
        if name != 'first':
            for file, value in item['test_sources'].items():
                if issued and file != 'handoff.cpp':
                    assert file == 'server_responses_program_test.cpp'
                    continue
                folder = HERE if file in ('handoff.cpp', 'probe.cpp') else (
                    ROOT/'src/server' if file == 'grammar_process.cpp' else ROOT/'tests')
                assert digest(folder/file) == value
    logs = evidence['logs']
    for num, total in [('01', 23), ('02', 2)]:
        names = logs['names-' + num + '.txt'].splitlines()
        assert len(set(names)) == len(names) == total
        assert logs['tests-' + num + '.log'].splitlines() == (
            ['[PASS] ' + n for n in names] + [f'{total} tests, {total} passed, 0 failed, 0 skipped'])
    assert 'responses_program_replay_uses_authenticated_emitter_version' in logs['names-01.txt']
    assert 'program_worker_file_output_shares_limits_and_is_opt_in' in logs['names-01.txt']
    assert set(logs['names-02.txt'].splitlines()) == {
        'responses_program_api_inline_document_and_video_are_frozen',
        'responses_program_api_inline_files_reject_external_and_over_budget'}
    old, new = ('expect=' + v + ' observed=' + v for v in ('undefined', 'function'))
    assert logs['cross-02.log'].splitlines() == [
        old, old, new, 'reject 400 invalid_program_state emitted=0', new, old]
    inventory = json.loads(logs['inventory.log'])
    assert inventory['inventory_current'] and inventory['mutation_checks'] == 41 and not inventory['errors']
    assert logs['semantics.log'].strip() == 'PASS'


def device(native, evidence):
    pkg = read(OLD/'registration/packages.json')['primary']
    plan, result = [read(HERE/name) for name in ('plan.json', 'result.json')]
    assert plan['previous'] == digest(OLD/'issued.json')
    assert plan['origin'] == digest(business.SOURCE/'fixtures.tar.gz')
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
    assert len(samples) == 51 and {p for row in samples for p in row['pids']} == {result['pid']}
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
    report = business.check(wire)
    assert report == read(HERE/'report.json') and report['answer'] == report['expected']
    assert report['source_sha256'] == read(HERE/'plan.json')['source']
    assert report['frames'] == 7 and report['events'] == 19
    assert json.loads(wire['dispatch']['body'])['output'][0]['code'] == business.CODE
    sdk = read(HERE/'sdk.json')
    assert set(sdk) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                        'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    expected = {k:v['valid'] for k,v in replay.cases(wire).items()}
    assert len(expected) == 26 and sum(expected.values()) == 22
    assert all(results == expected for results in sdk.values())


if __name__ == '__main__':
    native = read(HERE/'native.json')
    evidence = read(HERE/'checks.json.gz')
    builds(native, evidence)
    device(native, evidence)
    roundtrip()
    print('PASS: 23 native cases, v1/v2 handoff, Thor tool → 7 frames → red/blue, 156 SDK reads.')
