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
    previous = json.loads((HERE.parent/'serve-tool-choice-recovery-title-20261223'/'readback.json').read_bytes())
    assert row['source_commit'] == '0f48b0de93d77d7fb42f3b3cf21995786c956331'
    assert row['previous_archive_sha256'] == previous['final_archive_sha256'] == '64376d7f48422519f4525b66439123c40d1cbee0d97aabd12cd6a4f8a82621d3'
    assert row['final_archive_sha256'] == '1564a2bb04cb1d51dab3fbcc37236ba4ecf4088146e7552753b5ce6de74250fe'
    assert set(row['files']) == set(previous['files']) == set(clients.PROJECT_TITLE_FILES)
    changed = sorted(k for k, h in row['files'].items() if h != previous['files'][k])
    assert changed == row['changed'] == ['tools/serve_responses/stream_client.mjs',
                                        'tools/serve_responses/stream_client.py']
    assert all(sha256((ROOT/k).read_bytes()).hexdigest() == h for k, h in row['files'].items())
    guide = (HERE/'README.md').read_text()
    assert 'build/clients/1564a2bb04cb1d51dab3fbcc37236ba4ecf4088146e7552753b5ce6de74250fe/q4t-responses-project-title.tar.gz' in guide and 'build/clients/64376d7f48422519f4525b66439123c40d1cbee0d97aabd12cd6a4f8a82621d3/q4t-responses-project-title.tar.gz' in guide
    print('16 files, two updated Responses readers')
    return row


if __name__ == '__main__':
    assert not sys.flags.optimize
    proof = verify()
    if len(sys.argv) == 3:
        runpy.run_path(str(HERE.parent/'serve-agent-tool-replay-20261223'/'verify.py'))['replay'](
            sys.argv[1], sys.argv[2], proof)
    elif len(sys.argv) != 1:
        raise SystemExit('Optionally pass the archive and SDK path map inside the project lease')
