"""Collect memory-only SDK runs, omitting runner-specific asyncio traces."""
import gzip
import json
from pathlib import Path
import re
import sys

work = Path(sys.argv[1])
logs = {}
for version in ('2.8.1', '2.33.0', '3.42.1', '3.55.1'):
    output = ''.join((work/f'{part}-python-{version}.log').read_text() for part in ('verified', 'remote'))
    output = re.sub(r'Executing <Task .*? took [0-9.]+ seconds\n', '', output)
    rows = [json.loads((work/f'{part}-{version}.json').read_bytes()) for part in ('sdk', 'remote')]
    logs['python-'+version] = dict(chat=output, responses=rows)
for version in ('6.34.0', '7.47.0'):
    logs['node-'+version] = [(work/f'{prefix}-{version}.tap').read_text()
                              for prefix in ('verified-node', 'native-errors', 'remote-node')]
raw = json.dumps(logs, separators=(',', ':')).encode()
assert b'/home/' not in raw and b'Bearer ' not in raw and b'private note' not in raw
(work/'contracts.json.gz').write_bytes(gzip.compress(raw, mtime=0))
