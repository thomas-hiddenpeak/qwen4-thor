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
    previous = json.loads((HERE.parent/'serve-agent-tool-replay-title-20261223'/'readback.json').read_bytes())
    assert row['source_commit'] == '8c332ffa4be1e40eefb23c9f8cc30eff8c0269c9'
    assert row['previous_archive_sha256'] == previous['final_archive_sha256'] == '1564a2bb04cb1d51dab3fbcc37236ba4ecf4088146e7552753b5ce6de74250fe'
    assert row['final_archive_sha256'] == 'd39e3141eefed6b76fa5ae8c0f4c507fb109bef9ab71e818f2f651f0dbbeef57'
    assert set(row['files']) == set(previous['files']) == set(clients.PROJECT_TITLE_FILES)
    changed = sorted(k for k, h in row['files'].items() if h != previous['files'][k])
    assert changed == row['changed'] == ['tools/serve_responses/stream_client.d.mts', 'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py', 'tools/serve_responses/tool_input_recovery.mjs', 'tools/serve_responses/tool_input_recovery.py']
    assert all(sha256((ROOT/k).read_bytes()).hexdigest() == h for k, h in row['files'].items())
    guide = (HERE/'README.md').read_text()
    assert 'build/clients/d39e3141eefed6b76fa5ae8c0f4c507fb109bef9ab71e818f2f651f0dbbeef57/q4t-responses-project-title.tar.gz' in guide and 'build/clients/1564a2bb04cb1d51dab3fbcc37236ba4ecf4088146e7552753b5ce6de74250fe/q4t-responses-project-title.tar.gz' in guide
    print('16 files, 5 updates')
    return row


if __name__ == '__main__':
    assert not sys.flags.optimize
    proof = verify()
    if len(sys.argv) == 3:
        runpy.run_path(str(HERE.parent/'serve-followup-program-20261223'/'verify.py'))['replay'](
            sys.argv[1], sys.argv[2], proof)
    elif len(sys.argv) != 1:
        raise SystemExit('Optionally pass the archive and SDK path map inside the project lease')
