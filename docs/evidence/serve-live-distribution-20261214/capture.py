"""Read the registered packages and compare the reviewed artifacts before a paired build."""
from pathlib import Path
import gzip
import hashlib
import json
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci import release_evidence as evidence, release_preflight as pre
from tools.serve_service import package

LIVE = HERE.parent/'serve-live-address-space-20261214'
ISSUED = HERE.parent/'serve-inference-contract-release-20261214'
PREVIEW = HERE.parent/'serve-memory-observation-20261214'


def main():
    commit = (HERE/'base.txt').read_text().strip()
    registered = package.read(ISSUED/'registration/packages.json')
    observed = {}
    workers = Path(sys.argv[1]).resolve(strict=True)
    result = subprocess.check_output([sys.executable, '-IB', ROOT/'tools/ci/release_preflight.py',
        'plan-distribution', '--registration', ISSUED/'issued.json', '--packages',
        ISSUED/'registration/packages.json', '--source-commit', commit,
        '--live-worker-record', (LIVE/'candidate.json').relative_to(ROOT)])
    plan = json.loads(result)
    expected = plan['live_workers']
    assert expected['files'] == package.read(LIVE/'candidate.json')['binaries']
    assert all(package.read_live_worker(workers/name, pin) for name, pin in expected['files'].items())
    snapshot = evidence.Snapshot(ROOT)
    for role in ('primary', 'fallback'):
        bundle = Path(registered[role]['package'])
        service = package.read(pre.checked(bundle/'manifest.json', plan['roles'][role]['manifest']))
        baseline = pre.live_worker_plan(ROOT, commit, str((LIVE/'baseline.json').relative_to(ROOT)))
        check = pre.verify_live_workers(bundle, service, baseline)
        assert check['engine'] == registered[role]['binary']
        try:
            pre.verify_live_workers(bundle, service, expected)
        except ValueError as error:
            reason = str(error)
            assert reason == 'Live worker executables differ from frozen review'
        else:
            raise AssertionError('Old worker set accepted')
        _, actual = pre.distribution_files(bundle, service)
        files = plan['roles'][role]
        assert actual == files['files'] | files['changes']
        observed[role] = dict(prior=check, rejection=reason, members=len(actual),
                              changes=sorted(files['changes']))
    work = ROOT/'build'
    with tempfile.TemporaryDirectory(dir=work) as temp:
        sources = Path(temp)/'sources.json'
        sources.write_bytes(gzip.decompress((PREVIEW/'sources.json.gz').read_bytes()))
        inputs = package.read(sources)
        assert snapshot.hashes(commit, inputs) == inputs
        preview = pre.preview_task_transitions(registered, ROOT, sources)
    assert preview == package.read(PREVIEW/'preview.json')
    print(json.dumps(dict(commit=commit, revision=plan['publication_revision'],
                          workers=expected, roles=observed, protocol_inputs=len(inputs),
                          preview_sha256=package.sha(PREVIEW/'preview.json'),
                          needs_review=preview['needs_review'], packages_verified=False,
                          plan_sha256=hashlib.sha256(result).hexdigest()), indent=2))


if __name__ == '__main__':
    main()
