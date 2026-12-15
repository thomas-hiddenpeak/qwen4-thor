"""Check original fault, real signed engine, quiescent accounting and SDK continuity."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = HERE.parent / 'serve-responses-group-20261215'
OLD = HERE.parent / 'serve-guardian-readers-20261215'
ACTOR = HERE.parent / 'serve-reader-provider-release-20261215'
sys.path[:0] = [str(HERE), str(ROOT), str(ACTOR)]
from tools.evalscope.nvml_process_query import verify_lease_samples
from capacity_actor import check_http
from verify import read, verify
import step


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def device():
    plan = read(HERE / 'plan.json')
    result = read(HERE / 'result.json')
    report = read(HERE / 'report.json')
    sdk = read(HERE / 'sdk.json')
    pkg = read(SOURCE / 'registration/packages.json')['fallback']
    lease = read(HERE / 'exit.json')
    samples = [json.loads(row) for row in
               gzip.decompress((HERE / 'samples.jsonl.gz').read_bytes()).splitlines()]
    verify_lease_samples(lease, samples)
    assert lease['lease_inherited_by_child'] and lease['nvml_session']['worker_reaped']
    assert len(samples) == 79 and {p for row in samples for p in row['pids']} == {result['pid']}
    assert plan['previous'] == digest(OLD / 'issued.json')
    assert plan['origin'] == digest(SOURCE / 'registration/packages.json')
    assert plan['driver'] == digest(HERE / 'run_thor.py') and plan['actor'] == digest(HERE / 'step.py')
    assert plan['ops'] == {k: digest(ROOT / 'tools/serve_ops' / (k + '.py'))
                           for k in ('diagnose', 'privacy')}
    assert plan['target'] == pkg['manifest_sha256']
    assert plan['protocol'] == pkg['protocol'] and plan['binary'] == pkg['binary']
    assert pkg['binary'] == read(SOURCE / 'programs.json')['fallback']['engine']
    assert result['role'] == 'fallback' and result['profile'] == 'light'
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
    assert sdk['events'] == 51 and sdk['transport'] == 'https' and sdk['official_python'] == '2.33.0'
    check_http(wire, sdk)
    print('Thor confirmed one decoder timeout, no restart and a new signed tool round trip.')


if __name__ == '__main__':
    verify()
    device()
