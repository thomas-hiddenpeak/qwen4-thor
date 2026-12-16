"""Replay stored wire responses with a verified, extracted client and local SDKs."""
import gzip
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
cfg = json.loads(Path(sys.argv[1]).read_bytes())
client = Path(sys.argv[2]) / 'client'
wire = gzip.decompress((here / 'wire.json.gz').read_bytes())
commands = [[sys.executable, '-IB', here / 'replay.py', client]]
for name, path in cfg['sdks'].items():
    if name.startswith('node-'):
        commands.append([cfg['node'], here / 'replay.mjs', client, path])
reports = [json.loads(subprocess.check_output(cmd, input=wire)) for cmd in commands]
assert reports == json.loads((here / 'readers.json').read_bytes())
print(len(reports), 'offline reader results match')
