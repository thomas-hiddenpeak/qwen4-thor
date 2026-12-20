"""Keep per-version transcripts without machine-specific paths or debug timing."""
import gzip
import json
from pathlib import Path
import re
import sys

directory = Path(sys.argv[1])
result = {}
for name in ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
             'node-6.34.0', 'node-7.47.0'):
    python = name.startswith('python')
    path = directory/('verified-' + name + ('.log' if python else '.tap'))
    output = re.sub(r'Executing <Task .*? took [0-9.]+ seconds\n', '', path.read_text())
    assert '/home/' not in output and 'Bearer ' not in output
    if python:
        assert 'Ran 4 tests' in output and output.endswith('\nOK\n')
    else:
        assert '# pass 4\n# fail 0' in output
    result[name] = output
(directory/'contracts.json.gz').write_bytes(gzip.compress(json.dumps(result).encode(), mtime=0))
