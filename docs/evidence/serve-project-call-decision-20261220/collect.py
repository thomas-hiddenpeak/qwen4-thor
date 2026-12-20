"""Collect process outputs on the test host without local paths or credentials."""
import gzip
import json
from pathlib import Path
import platform
import re
import sys

work = Path(sys.argv[1])
raw = {}
for path in sorted(work.iterdir()):
    if path.name in ('py.log', 'js.log', 'initial.log') or path.name.startswith(('python-', 'node-')):
        if path.suffix == '.json':
            raw[path.name] = json.loads(path.read_bytes())
        else:
            raw[path.name] = re.sub(r'Executing <Task .*? took [0-9.]+ seconds\n', '', path.read_text().replace(str(Path.cwd()), "$ROOT"))
data = json.dumps(raw, ensure_ascii=False).encode()
assert b'/home/' not in data and b'Bearer ' not in data
(work/'contracts.json.gz').write_bytes(gzip.compress(data, mtime=0))
host = dict(arch=platform.machine(), model=Path('/proc/device-tree/model').read_text().strip('\0'))
(work/'host.json').write_text(json.dumps(host, indent=2)+'\n')
