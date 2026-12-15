"""Seed a private HTTP fixture with six archival streams and three conflicts."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from check import records


def fixtures():
    needed = {'mcp-native-tunnel', 'shell-replay', 'python-replay', 'web-offline',
              'file-hidden', 'discovery-server-custom', 'mcp-arguments',
              'python-code', 'shell-result'}
    rows = {}
    cases = {}
    for name, record, origin in records():
        if name not in needed:
            continue
        events = record['events']
        result = record['response']
        if 'source' in origin:
            # Preserve the original row under its actual ID for comparison.
            result['id'] = 'resp_' + sha256(name.encode()).hexdigest()[:32]
            for event in events:
                if 'response' in event:
                    event['response']['id'] = result['id']
        rows[name] = record
        cases[name] = dict(original='original' in origin, count=len(events),
                           kinds=[i['type'] for i in result['output']],
                           id=result['id'], status=result['status'])
    assert set(rows) == needed and len({case['id'] for case in cases.values()}) == 9
    return rows, cases


if __name__ == '__main__':
    rows, cases = fixtures()
    folder = Path(sys.argv[1]).resolve() / 'isolated'
    folder.mkdir(mode=0o700)
    data = ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows.values())
    ids = subprocess.check_output([sys.argv[2], folder/'objects'], input=data.encode(), timeout=30)
    assert ids.decode().splitlines() == [case['id'] for case in cases.values()]
    (folder/'cases.json').write_text(json.dumps(cases, indent=2) + '\n')
