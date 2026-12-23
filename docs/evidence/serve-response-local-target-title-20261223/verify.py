"""Check this delivery and optionally exercise the unpacked reader."""
import json
from hashlib import sha256
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci import client_handoff as clients


def verify():
    row = json.loads((HERE/'readback.json').read_bytes())
    previous = json.loads((HERE.parent/'serve-followup-program-title-20261223'/'readback.json').read_bytes())
    assert row['source_commit'] == '83fa2269bf5439b97c978bb2b2f98edde40eafd4'
    assert row['previous_archive_sha256'] == previous['final_archive_sha256'] == 'd39e3141eefed6b76fa5ae8c0f4c507fb109bef9ab71e818f2f651f0dbbeef57'
    assert row['final_archive_sha256'] == 'fe78d95983e3153a6b6df0e98c47854afa6ed0eb231fea09266f69a48ec51c16'
    assert set(row['files']) == set(previous['files']) == set(clients.PROJECT_TITLE_FILES)
    changed = sorted(k for k, h in row['files'].items() if h != previous['files'][k])
    assert changed == row['changed'] == ['tools/serve_responses/stream_client.mjs',
                                        'tools/serve_responses/stream_client.py']
    assert all(sha256((ROOT/k).read_bytes()).hexdigest() == h for k, h in row['files'].items())
    guide = (HERE/'README.md').read_text()
    assert 'build/clients/fe78d95983e3153a6b6df0e98c47854afa6ed0eb231fea09266f69a48ec51c16/q4t-responses-project-title.tar.gz' in guide and 'build/clients/d39e3141eefed6b76fa5ae8c0f4c507fb109bef9ab71e818f2f651f0dbbeef57/q4t-responses-project-title.tar.gz' in guide
    print('16 files, two updated Responses readers')
    return row


if __name__ == '__main__':
    assert not sys.flags.optimize
    proof = verify()
    if len(sys.argv) == 3:
        runpy.run_path(str(HERE.parent/'serve-response-local-target-20261223'/'verify.py'))['replay'](
            sys.argv[1], sys.argv[2], proof)
    elif len(sys.argv) != 1:
        raise SystemExit('Optionally pass the archive and SDK path map inside the project lease')
