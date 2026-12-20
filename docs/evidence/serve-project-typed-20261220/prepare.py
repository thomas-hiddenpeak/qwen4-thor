"""Prepare the typed variant of the verified beta query in a fresh work directory."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
BASE = HERE.parent/'serve-project-beta-20261220'
ROOT = HERE.parents[2]
pins = json.loads((HERE.parent/'serve-response-action-refusal-20261220/readback.json').read_bytes())
stage, archive = (Path(a).resolve(strict=True) for a in sys.argv[1:])
assert __debug__ and stage.parent == ROOT/'.q4t-work'
assert sha256(archive.read_bytes()).hexdigest() == pins['final_archive_sha256']
with tarfile.open(archive) as bundle:
    for path, pin in pins['files'].items():
        content = bundle.extractfile(path).read()
        assert sha256(content).hexdigest() == pin and (ROOT/path).read_bytes() == content
        target = stage/'client'/path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as out:
            out.write(content)


def adapt(name, *edits):
    source = (BASE/name).read_text()
    for old, new in edits:
        assert source.count(old) == 1, old
        source = source.replace(old, new)
    compile(source, name, 'exec')
    with (stage/name).open('x') as out:
        out.write(source)


adapt('matrix.py',
      ('record = RecordedResponses()', 'record = RecordedResponses()\n    record.structured()'),
      ('root, api, beta=beta,', 'root, api, beta=beta, structured=True,'))
adapt('driver.py', ('serve-structured-phase-20261219', 'serve-response-action-refusal-20261220'))
adapt('action.py')
adapt('exercise.py',
      ("config = dict(tenant='alpha'", "config = dict(structured=True, tenant='alpha'"))
