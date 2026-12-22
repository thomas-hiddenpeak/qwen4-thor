"""Check the exact inputs distributed in both independent SDK archives."""
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT))
from tools.ci import client_handoff as clients


def proof(folder):
    return json.loads((HERE.parent/folder/'readback.json').read_bytes())


def verify():
    current=proof(HERE.name)
    old=proof('serve-page-project-20261222')
    other=proof('serve-sdk-project-defaults-20261222')
    assert current['previous_archive_sha256']==old['final_archive_sha256']
    assert set(current['files'])==set(old['files'])==set(clients.FOLLOWUP_FILES)
    changed=sorted(p for p,h in current['files'].items() if h!=old['files'][p])
    assert current['changed']==changed==['tools/serve_responses/stream_client.py','tools/serve_responses/write_client.py']
    assert set(other['files'])==set(clients.FILES)
    for name in current['files'].keys() & other['files'].keys():
        assert current['files'][name]==other['files'][name]
    assert current['source_commit']=='39a90b9b3d4081057ed55f1e72d3602b07087271'
    assert current['final_archive_sha256']=='6577fea7b4dbd209c2dc58d971167ed16b5a3a626e24f9ad636c1f0a64a4d711'
    print('10 delivery files, two changes, matching shared readers')


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    verify()
