"""Check the incremental plan without re-reading a device or starting a service."""
from hashlib import sha256
from pathlib import Path
import json

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent/'serve-inference-contract-release-20261214'
LIVE = HERE.parent/'serve-live-address-space-20261214'
PREVIEW = HERE.parent/'serve-memory-observation-20261214'
BASE = HERE.parent/'serve-recovery-distribution-20261214'


def read(name):
    return json.loads((HERE/name).read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def main():
    captured = read('observed.json')
    plan = read('plan.json')
    previous = read(BASE/'distribution-plan.json')
    packages = read(ISSUED/'registration/packages.json')
    assert plan['source_commit'] == captured['commit'] == (HERE/'base.txt').read_text().strip()
    assert plan['publication_revision'] == captured['revision'] == 782
    assert plan['format'] == 'q4t-incremental-distribution-v2'
    assert previous['format'] == 'q4t-incremental-distribution-v1'
    assert captured['plan_sha256'] == digest(HERE/'plan.json')
    new = LIVE/'candidate.json'
    assert plan['live_workers'] == captured['workers'] == dict(
        files=read(new)['binaries'], record=str(new.relative_to(ROOT)), sha256=digest(new))
    assert captured['preview_sha256'] == digest(PREVIEW/'preview.json')
    preview = read(PREVIEW/'preview.json')
    assert captured['protocol_inputs'] == preview['source_count'] == 1152
    assert captured['needs_review'] == preview['needs_review'] == 6
    assert captured['packages_verified'] is preview['candidate_packages_verified'] is False
    readers = {'engine/clients/tools/serve_responses/stream_client.' + suffix
               for suffix in ('py', 'mjs', 'd.mts')}
    assert set(plan['roles']) == {'primary', 'fallback'}
    for role, row in plan['roles'].items():
        old = previous['roles'][role]
        result = captured['roles'][role]
        assert row['manifest'] == old['manifest'] == packages[role]['manifest_sha256']
        assert row['release'] == old['release']
        assert row['changes'] == old['changes'] and len(row['changes']) == 19
        assert result['changes'] == sorted(row['changes'])
        assert len(row['files']) == result['members'] == 203
        assert old['files'].keys() == row['files'].keys()
        assert {k for k, v in row['files'].items() if v != old['files'][k]} == readers
        for member in readers:
            assert row['files'][member] == digest(ROOT/member.removeprefix('engine/clients/'))
        prior = result['prior']
        assert prior['engine'] == packages[role]['binary']
        assert prior['record_sha256'] == digest(LIVE/'baseline.json')
        assert prior['files'] == read(LIVE/'baseline.json')['binaries']
        assert prior['files'] == read(LIVE/'thor.json')['registered'][role]['workers']
        assert all(prior['files'][k] != v for k, v in plan['live_workers']['files'].items())
        assert result['rejection'] == 'Live worker executables differ from frozen review'
    report = (HERE/'unit.log').read_text()
    assert report.count(' ... ok') == 32 and report.rstrip().endswith('OK')
    print('Reviewed 203 distribution members per role and three separate Live workers. '
          'Both installed sets differ. Six directions still need real packages.')


if __name__ == '__main__':
    main()
