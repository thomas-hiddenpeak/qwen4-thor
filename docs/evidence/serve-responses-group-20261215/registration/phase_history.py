"""Count parallel work during both actual attempts. Only the final run qualifies."""
from datetime import datetime
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def windows(phase, suite):
    dt = datetime.fromisoformat
    first = json.loads((HERE / 'phase-incomplete.json').read_bytes())
    attempt = first['attempt']
    job = first['job']
    incomplete = first['partial_suite']
    assert attempt['attempt'] == job['run_attempt'] == 1
    assert attempt['headSha'] == job['head_sha'] == phase['commit']
    assert attempt['url'] == phase['run'] and job['html_url'].startswith(phase['run'] + '/job/')
    assert job['name'] == 'phase-host-contracts' and job['conclusion'] == 'failure'
    assert attempt['status'] == 'completed' and attempt['conclusion'] == 'failure'
    assert [step['conclusion'] for step in job['steps']] == ['success', 'failure']
    assert job['steps'][-1]['name'] == 'Run all public host contracts'
    assert incomplete['name'] == suite['suite'] == 'q4t_public_host_contracts'
    assert not incomplete['accepted'] and incomplete['passed_before_timeout'] == 4211
    assert incomplete['passed_ctest_targets'] + 1 == incomplete['total_ctest_targets'] == 65
    assert incomplete['observed_seconds'] >= incomplete['timeout_seconds'] == 600
    assert phase['checked'] and phase['attempt'] == 2
    assert suite['failed'] == suite['skipped'] == 0
    assert suite['total'] == suite['passed'] > 4239
    assert suite['url'].startswith(phase['run'] + '/job/') and suite['url'] != job['html_url']
    a, b = dt(job['started_at']), dt(job['completed_at'])
    c, d = dt(suite['job_started']), dt(suite['job_completed'])
    assert a < b <= c < d and (b - a).total_seconds() == first['job_seconds']
    assert (d - c).total_seconds() == suite['job_seconds']
    return ((a, b), (c, d))


def overlap_seconds(interval, jobs):
    return round(sum(max(0, (min(last, interval[1]) - max(first, interval[0])).total_seconds())
                     for first, last in jobs), 3)
