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
    previous = json.loads((HERE.parent/'serve-agent-tool-replay-package-20261223'/'readback.json').read_bytes())
    assert row['source_commit'] == '8c332ffa4be1e40eefb23c9f8cc30eff8c0269c9'
    assert row['previous_archive_sha256'] == previous['final_archive_sha256'] == 'af882f5505edf57ade1142d3dd7eb2266a289068c3f9644c404c82e205722038'
    assert row['final_archive_sha256'] == '6bd7af2e0289d52fd70a2883b49bcdd399905544e2764fbf0124ae27355d9750'
    assert set(row['files']) == set(previous['files']) == set(clients.FOLLOWUP_FILES)
    changed = sorted(k for k, h in row['files'].items() if h != previous['files'][k])
    assert changed == row['changed'] == ['tools/serve_responses/stream_client.d.mts', 'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py', 'tools/serve_responses/tool_input_recovery.mjs', 'tools/serve_responses/tool_input_recovery.py']
    assert all(sha256((ROOT/k).read_bytes()).hexdigest() == h for k, h in row['files'].items())
    guide = (HERE/'README.md').read_text()
    assert 'build/clients/6bd7af2e0289d52fd70a2883b49bcdd399905544e2764fbf0124ae27355d9750/q4t-responses-tool-followup.tar.gz' in guide and 'build/clients/af882f5505edf57ade1142d3dd7eb2266a289068c3f9644c404c82e205722038/q4t-responses-tool-followup.tar.gz' in guide
    print('10 files, 5 updates')
    return row


if __name__ == '__main__':
    assert not sys.flags.optimize
    proof = verify()
    if len(sys.argv) == 3:
        runpy.run_path(str(HERE.parent/'serve-followup-program-20261223'/'verify.py'))['replay'](
            sys.argv[1], sys.argv[2], proof)
    elif len(sys.argv) != 1:
        raise SystemExit('Optionally pass the archive and SDK path map inside the project lease')
