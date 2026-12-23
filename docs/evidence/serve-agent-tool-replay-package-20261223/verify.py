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
    previous = json.loads((HERE.parent/'serve-tool-choice-recovery-package-20261223'/'readback.json').read_bytes())
    assert row['source_commit'] == 'bc95268c6fd979e06867a993e37498414de2ab5e'
    assert row['previous_archive_sha256'] == previous['final_archive_sha256'] == 'e88d2cf9f37b689f7e7a1b5d02adc1666b174a4b4a68e2509dd9df7f495faa1c'
    assert row['final_archive_sha256'] == 'c7a58701d275583394284118aef6365fc0057a00c37f7f6f4c3d4c7cf7cd0089'
    assert set(row['files']) == set(previous['files']) == set(clients.FOLLOWUP_FILES)
    changed = sorted(k for k, h in row['files'].items() if h != previous['files'][k])
    assert changed == row['changed'] == ['tools/serve_responses/stream_client.mjs',
                                        'tools/serve_responses/stream_client.py']
    assert all(sha256((ROOT/k).read_bytes()).hexdigest() == h for k, h in row['files'].items())
    guide = (HERE/'README.md').read_text()
    assert 'build/clients/c7a58701d275583394284118aef6365fc0057a00c37f7f6f4c3d4c7cf7cd0089/q4t-responses-tool-followup.tar.gz' in guide and 'build/clients/e88d2cf9f37b689f7e7a1b5d02adc1666b174a4b4a68e2509dd9df7f495faa1c/q4t-responses-tool-followup.tar.gz' in guide
    print('10 files, two updated Responses readers')
    return row


if __name__ == '__main__':
    assert not sys.flags.optimize
    proof = verify()
    if len(sys.argv) == 3:
        runpy.run_path(str(HERE.parent/'serve-agent-tool-replay-20261223'/'verify.py'))['replay'](
            sys.argv[1], sys.argv[2], proof)
    elif len(sys.argv) != 1:
        raise SystemExit('Optionally pass the archive and SDK path map inside the project lease')
