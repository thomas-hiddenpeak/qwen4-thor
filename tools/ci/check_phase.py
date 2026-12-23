"""Bind a successful integrated host run to an exact release candidate."""
import argparse
import json
import re
import subprocess

REPO = 'thomas-hiddenpeak/qwen4-thor'
WORKFLOW = '.github/workflows/host-checks.yml'


def select(runs, head):
    rows = [r for r in runs if r['head_sha'] == head and r['path'].split('@')[0] == WORKFLOW
            and r['name'] == 'Phase host contracts' and
            (r['event'] == 'workflow_dispatch' or
             r['event'] == 'push' and (r['head_branch'] or '').startswith('q4t-rc-'))]
    if not rows:
        raise ValueError('Dispatch Phase host contracts for this candidate or push its q4t-rc-* tag')
    run = max(rows, key=lambda row: row['id'])
    if (run['status'], run['conclusion']) != ('completed', 'success'):
        raise ValueError(f"Phase run {run['id']} is {run['status']} / {run['conclusion']}")
    return run


def verify_job(jobs):
    job, = [j for j in jobs if j['name'] == 'phase-host-contracts']
    passed = {s['name'] for s in job['steps'] if s['conclusion'] == 'success'}
    if job['conclusion'] != 'success' or not {'Build with warnings as errors', 'Run all public host contracts'} <= passed:
        raise ValueError('The integrated build and host contracts must both have executed')


def api(endpoint):
    return json.loads(subprocess.check_output(['gh', 'api', f'repos/{REPO}/actions/{endpoint}'], timeout=45))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('candidate', help='exact 40-character candidate commit')
    arg = parser.parse_args().candidate
    if not re.fullmatch('[a-f0-9]{40}', arg):
        parser.error('Provide the full candidate commit')
    found = select(api(f'workflows/host-checks.yml/runs?head_sha={arg}&per_page=100')['workflow_runs'], arg)
    verify_job(api(f"runs/{found['id']}/attempts/{found['run_attempt']}/jobs")['jobs'])
    print(json.dumps(dict(commit=arg, run=found['html_url'], attempt=found['run_attempt'], checked=True)))
