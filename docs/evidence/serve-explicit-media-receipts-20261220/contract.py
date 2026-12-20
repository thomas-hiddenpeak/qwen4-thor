"""Optional schema and native provenance checks from the repository root."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_protocol.check_contract import load_validators

assert ROOT == Path.cwd()
source = '2bb1c1642d3538623a000ee63a578a83b93fd2b6'
prior = HERE.parent/'serve-sdk-reference-receipts-20261218'
cases = runpy.run_path(str(HERE/'cases.py'))
native = cases['read']('sources.json.gz')
for path, begin, end in [
        ('src/server/file_input.cpp', b'bool Metadata(', b'ObjectReply ReadLocalFileInput('),
        ('src/server/responses_state.cpp', b'ObjectReply CheckInputMedia(', b'void Default(')]:
    old = subprocess.check_output(['git', 'show', source+':'+path])
    assert sha256(old).hexdigest() == native[path]
    current = Path(path).read_bytes()
    assert old[old.index(begin):old.index(end)] == current[current.index(begin):current.index(end)]
for path in ('src/server/conversation_state.cpp', 'src/server/contracts/openai_item_types_v1.json'):
    assert sha256(Path(path).read_bytes()).hexdigest() == native[path]
refs = json.loads(gzip.decompress((HERE/'references.json.gz').read_bytes()))
assert refs == runpy.run_path(str(prior/'cases.py'))['fixtures']()
rows = [row for row in cases['fixtures']()['rows'] if not row['name'].startswith('reference/')]
admission = load_validators()['conversation_items_create']
assert len(rows) == 109 and len(refs['rows']) == 53
for row in rows:
    assert admission.is_valid(row['body']) == row['expected'], row['name']
print('109 explicit request contracts, 53 reference controls and native media routines verified')
