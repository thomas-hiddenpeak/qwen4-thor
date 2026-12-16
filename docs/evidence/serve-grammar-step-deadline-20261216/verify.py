"""Offline verification of the late-mask regression, service timeout and tool continuity."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = HERE.parent / 'serve-responses-group-20261215'
OLD = HERE.parent / 'serve-storage-guard-release-20261216'
ACTOR = HERE.parent / 'serve-reader-provider-release-20261215'
sys.path[:0] = [str(HERE), str(ROOT), str(ACTOR)]
from tools.evalscope.nvml_process_query import verify_lease_samples
from capacity_actor import check_http
def read(p):
    value = p.read_bytes()
    return json.loads(gzip.decompress(value) if p.suffix=='.gz' else value)


import step


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def device():
    plan = read(HERE / 'plan.json')
    result = read(HERE / 'result.json')
    report = read(HERE / 'report.json')
    sdk = read(HERE / 'sdk.json')
    pkg = read(OLD / 'registration/packages.json')['primary']
    lease = read(HERE / 'lease.json')
    samples = [json.loads(row) for row in
               gzip.decompress((HERE / 'samples.jsonl.gz').read_bytes()).splitlines()]
    verify_lease_samples(lease, samples)
    assert lease['lease_inherited_by_child'] and lease['nvml_session']['worker_reaped']
    assert len(samples) == 80 and {p for row in samples for p in row['pids']} == {result['pid']}
    assert plan['previous'] == digest(OLD / 'issued.json')
    assert plan['origin'] == digest(SOURCE / 'capacity.wire.tar.gz')
    assert plan['driver'] == digest(HERE / 'run_thor.py') and plan['actor'] == digest(HERE / 'step.py')
    assert plan['ops'] == {k: digest(ROOT / 'tools/serve_ops' / (k + '.py'))
                           for k in ('diagnose', 'privacy')}
    assert plan['target'] == pkg['manifest_sha256']
    native = read(HERE/'native.json')
    assert plan['protocol'] == native['protocol'] and plan['binary'] == native['engine']
    assert native['prior'] == pkg['binary'] and native['prior_protocol'] == pkg['protocol']
    assert native['prior'] != native['engine'] and native['protocol'] != native['prior_protocol']
    assert result['role'] == 'source-light' and result['profile'] == 'light'
    assert plan['limits'] == dict(model_starts=1, transient_stops=1, public_calls=6,
                                  generation_submissions=3, seconds=480)
    observed = read(HERE/'timing.json')
    time, end = observed['timing'], observed['end']
    assert time['kind'] == 'grammar-step' and time['id_hash'] == end['id_hash']
    assert end['reason'] == step.TARGET and end['outcome'] == 'error' and end['released'] == 1
    assert time['phase'] == 'reply' and time['step'] == 2
    assert time['elapsed_us'] >= 2000000 and time['phase_us'] >= 2000000
    assert 0 < time['max_poll_gap_us'] < time['sampled_us'] <= time['elapsed_us']
    assert time['sampled_us'] > 1700000 and time['worker_cpu_us'] == 0
    assert time['elapsed_us'] / 1000 <= report['stop_to_reply_ms'] < end['elapsed_ms']
    assert sdk['reader_sha256'] == digest(ROOT/'tools/serve_responses/program_client.py')
    assert sdk['stream_reader_sha256'] == digest(ROOT/'tools/serve_responses/stream_client.py')
    assert result['status'] == 'PASS' and result['exit'] == 0 and result['ports_released']
    assert result['protected_unchanged'] and len(plan['protected']) == 20
    assert result['seconds'] < plan['limits']['seconds'] == 480
    assert result['model_starts'] == result['fault_injections'] == 1
    assert result['model_requests'] == 3 and result['public_calls'] == 6
    assert result['model_restarts'] == 0 and report['same_model']
    stop = report['stop']
    assert stop['stopped'] and stop['stage'] == 'decode'
    assert stop['pid'] != stop['model_pid'] == result['pid']
    assert stop['worker_start'] >= stop['model_start'] > 0
    assert report['released'] == [1, 1, 1]
    assert report['status'] == 503 and report['code'] == step.TARGET
    failure = HERE / 'failure.wire'
    assert report['body_sha256'] == digest(failure)
    step.validate_failure(report['status'], failure.read_bytes())
    assert report['observed'] == dict(request_ends={step.TARGET: 1}, http_errors={step.TARGET: 1},
                                      current_process_proven=False)
    for label, attempts, errors in (('initial', 0, 0), ('failed', 1, 1), ('final', 3, 1)):
        row = report[label]
        assert all(row[k] == 0 for k in step.IDLE)
        assert row['structured_compile_timeouts_total'] == 0
        assert row['structured_workers_started_total'] == row['structured_workers_reaped_total'] == attempts
        assert row['requests_total'] == attempts and row['requests_error_total'] == errors
        assert row['requests_success_total'] == attempts - errors
    wire = json.loads(gzip.decompress((HERE / 'http.json.gz').read_bytes()))
    assert wire['dispatch']['request'] == step.request_from_archive(SOURCE)
    assert sdk['events'] == 51 and sdk['transport'] == 'https' and sdk['official_python'] == '2.8.1'
    check_http(wire, sdk)
    print('Thor confirmed one decoder timeout, no restart and a new project record lookup with SSE.')


def verify():
    accepted = HERE.parent/'serve-responses-read-memory-20261216'
    parent = read(accepted/'native.json')
    native = read(HERE/'native.json')
    obs = read(HERE/'checks.json.gz')
    host = obs['host']
    assert host['arch']=='aarch64' and 'Thor' in host['model']
    pub = read(OLD/'issued.json')['publication']
    assert host['revision']==pub['publication_revision']==792
    assert host['registered_state']==pub['desired']=='STOPPED'
    assert host['no_active_test_processes'] and host['credentials_removed'] and host['lease_released']
    events = obs['events']
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert events[-1]['status']=='COMPLETED'
    assert events[-1]['monotonic']-events[0]['monotonic']==host['seconds']<480
    sources = read(HERE/'sources.json.gz')
    assert len(sources)==native['sources']==1152
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest()==native['source_manifest']
    same = read(accepted/'sources.json.gz')
    delta = {'include/q4t/server/structured_decoder.h','src/server/structured_decoder.cpp',
             'src/server/chat_generation.cpp'}
    assert set(native['changed'])==set(parent['changed'])|delta
    assert {k for k in sources if sources[k]!=same[k]}==delta
    for key,(old,new) in native['changed'].items():
        assert new==sources[key]==digest(ROOT/key) and old!=new
        if key in delta:
            assert same[key]==old
        else:
            assert parent['changed'][key]==[old,new]
    assert native['prior_server']==read(OLD/'primary-linked.json')['libraries']['libq4t_server.a']
    deps = obs['deps']
    assert deps['checked']==631 and set(deps['source'])==set(native['objects'])
    assert len(deps['source'])==44 and set(deps['depfiles'])<=set(deps['source'])
    for name,build in obs['builds'].items():
        source = 'extra.cpp' if name=='extra' else 'probe.cpp'
        assert build['test_sources']=={source:digest(HERE/source)}
        origin = parent if name=='before' else native
        assert build['source_manifest']==origin['source_manifest']
        assert build['linked']['libq4t_server.a']==origin['server']
        assert build['inputs']==native['sources']
    logs = obs['logs']
    assert 'delay=1 elapsed_ms=2050 accepted=1 token_returned=1 timeout=0 reaped=0' in logs['before.log']
    assert '1 tests, 0 passed, 1 failed' in logs['before.log']
    assert 'delay=1 elapsed_ms=2051 accepted=0 token_returned=0 timeout=1 reaped=1' in logs['after.log']
    assert '16 tests, 16 passed, 0 failed, 0 skipped' in logs['after.log']
    assert '3 tests, 3 passed, 0 failed, 0 skipped' in logs['extra.log']
    assert 'child_clock_denials=1 accepted=1' in logs['extra.log']
    assert 'phase=reply step=3 elapsed_us=2040082 gap_us=2040079 terminated=0' in logs['extra.log']
    assert 'structured_decoder_step_deadline_does_not_publish_a_sample' in logs['extra.log']
    for name,total in [('ops',40),('controls',2)]:
        assert f'Ran {total} tests' in logs[name+'.log'] and logs[name+'.log'].strip().endswith('OK')
    assert 'warning:' not in logs['native.log'] and 'error:' not in logs['native.log']
    inventory = json.loads(logs['inventory.log'])
    assert inventory['inventory_current'] and inventory['mutation_checks']==41 and not inventory['errors']
    assert logs['semantics.log'].strip()=='PASS'
    print('CPU: old late success, 19 decoder cases, 40 operator checks, two driver controls.')


if __name__ == '__main__':
    verify()
    device()
