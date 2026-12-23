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
    previous = json.loads((HERE.parent/'serve-followup-program-reader-20261223'/'readback.json').read_bytes())
    assert row['source_commit'] == '1d75391a0845fdad1bf8e7e8daf6b1988e88431a'
    assert row['previous_archive_sha256'] == previous['final_archive_sha256'] == '767cdb69646cd0ff9a1dce3b47cc621fe762b9dc30cfbe1e2ec7aba39ec341c6'
    assert row['final_archive_sha256'] == '0d81da1c825aff508a770478aaa6a48db03664c704e33f3b8a1b9b3c0de82ae2'
    assert set(row['files']) == set(previous['files']) == set(clients.FILES)
    changed = sorted(k for k, h in row['files'].items() if h != previous['files'][k])
    assert changed == row['changed'] == ['tools/serve_responses/stream_client.mjs',
                                        'tools/serve_responses/stream_client.py']
    assert all(sha256((ROOT/k).read_bytes()).hexdigest() == h for k, h in row['files'].items())
    guide = (HERE/'README.md').read_text()
    assert 'build/clients/0d81da1c825aff508a770478aaa6a48db03664c704e33f3b8a1b9b3c0de82ae2/q4t-chat-responses-handoff.tar.gz' in guide and 'build/clients/767cdb69646cd0ff9a1dce3b47cc621fe762b9dc30cfbe1e2ec7aba39ec341c6/q4t-chat-responses-handoff.tar.gz' in guide
    print('8 files, two updated Responses readers')
    return row


if __name__ == '__main__':
    assert not sys.flags.optimize
    proof = verify()
    if len(sys.argv) == 3:
        runpy.run_path(str(HERE.parent/'serve-response-local-target-20261223'/'verify.py'))['replay'](
            sys.argv[1], sys.argv[2], proof)
    elif len(sys.argv) != 1:
        raise SystemExit('Optionally pass the archive and SDK path map inside the project lease')
