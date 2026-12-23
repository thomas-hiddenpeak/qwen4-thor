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
    previous = json.loads((HERE.parent/'serve-agent-tool-replay-reader-20261223'/'readback.json').read_bytes())
    assert row['source_commit'] == '17c2ed8faf1c0a1e2a11dd0c8906bbd48c34c76c'
    assert row['previous_archive_sha256'] == previous['final_archive_sha256'] == '8bf8288a869eb4e5691a5aa25f2a5dec1908623255e5b013e61cca176e8eb3b7'
    assert row['final_archive_sha256'] == '05a03dcb9a4d6ec9d041f8df9734c8b667750a11f5cf7da0aaaf88df0dc64ab1'
    assert set(row['files']) == set(previous['files']) == set(clients.FILES)
    changed = sorted(k for k, h in row['files'].items() if h != previous['files'][k])
    assert changed == row['changed'] == ['tools/serve_responses/stream_client.d.mts', 'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    assert all(sha256((ROOT/k).read_bytes()).hexdigest() == h for k, h in row['files'].items())
    guide = (HERE/'README.md').read_text()
    assert 'build/clients/05a03dcb9a4d6ec9d041f8df9734c8b667750a11f5cf7da0aaaf88df0dc64ab1/q4t-chat-responses-handoff.tar.gz' in guide and 'build/clients/8bf8288a869eb4e5691a5aa25f2a5dec1908623255e5b013e61cca176e8eb3b7/q4t-chat-responses-handoff.tar.gz' in guide
    print('8 files, 3 updates')
    return row


if __name__ == '__main__':
    assert not sys.flags.optimize
    proof = verify()
    if len(sys.argv) == 3:
        runpy.run_path(str(HERE.parent/'serve-followup-program-20261223'/'verify.py'))['replay'](
            sys.argv[1], sys.argv[2], proof)
    elif len(sys.argv) != 1:
        raise SystemExit('Optionally pass the archive and SDK path map inside the project lease')
