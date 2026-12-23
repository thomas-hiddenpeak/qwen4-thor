"""Verify the extended client package and replay without importing the checkout."""
import json
from pathlib import Path
import runpy
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0,str(ROOT))
from tools.ci import client_handoff as clients

ORIGINAL = HERE.parent/'serve-project-title-package-20261223'
SUITE = HERE.parent/'serve-prompt-function-schema-20261223'


def verify():
    proof = json.loads((HERE/'readback.json').read_bytes())
    previous = json.loads((HERE.parent/'serve-prompt-catalog-tools-title-20261223'/'readback.json').read_bytes())
    assert proof['source_commit'] == '13e182e61545f337f7fa77c74b4c4027a62df040'
    assert proof['previous_archive_sha256'] == previous['final_archive_sha256']
    digest = proof['final_archive_sha256']
    assert digest == '3387e5c8af31ba05ae384d971d342922f41cacf3804d45173d52cea049550a64'
    assert f'build/clients/{digest}/{clients.PROJECT_TITLE_PACKAGE}' in (HERE/'README.md').read_text()
    files = proof['files']
    assert len(files) == 16 and set(files) == set(previous['files']) == set(clients.PROJECT_TITLE_FILES)
    changes = sorted(p for p in files if files[p] != previous['files'][p])
    for key, name in [('standalone','reader'),('followup','package')]:
        record = HERE.parent/f'serve-prompt-function-schema-{name}-20261223'/'readback.json'
        other = json.loads(record.read_bytes())
        assert proof['compared_archives'][key] == other['final_archive_sha256']
        assert all(files[p] == h for p,h in other['files'].items())
        if key == 'followup':
            assert changes == proof['changed'] == other['changed']
            assert proof['source_commit'] == other['source_commit']
    print('16 files, all shared files match, three Responses files updated')
    return proof


def replay(archive, sdk, proof):
    original = runpy.run_path(str(ORIGINAL/'verify.py'))
    with tempfile.TemporaryDirectory(dir=archive.parent) as temporary:
        root = Path(temporary)
        original['unpack'](root, archive, proof)
        assert original['direct'](root) == json.loads((ORIGINAL/'direct.json').read_bytes())
        if sdk is not None:
            original['replay'](root,sdk)
            suite = runpy.run_path(str(SUITE/'verify.py'))
            for samples, expected in suite['verify']():
                assert suite['collect'](root,json.loads(sdk.read_bytes()),samples) == expected
                count = sum(len(log) for sdk_runs in expected['results'].values()
                            for mode, log in sdk_runs.items() if mode != 'version')
                print(count, 'registered function schema cases matched')
        assert {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()} == set(proof['files'])
        print('18 direct checks passed with only the 16 archive files present')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    proof = verify()
    if len(sys.argv) in (2,3):
        replay(Path(sys.argv[1]).resolve(),Path(sys.argv[2]) if len(sys.argv)==3 else None,proof)
    elif len(sys.argv) != 1:
        raise SystemExit('Optionally pass an archive, then an SDK path map under a project lease')
