"""Prepare the isolated driver from the immediately preceding TLS check."""
import hashlib
import json
from pathlib import Path
import shutil
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
stage = root/'.q4t-work'/here.name
prior = here.parent/'serve-chatkit-session-status-20261220'
source = (prior/'device.py').read_bytes()
receipt = json.loads((prior/'change-validation.json').read_bytes())
assert hashlib.sha256(source).hexdigest() == receipt['artifacts'][str((prior/'device.py').relative_to(root))]
code = source.decode()
old = "cfg['model'],out,get,proc,gateway.process)"
assert code.count(old) == 1 and code.count(prior.name) == 1
code = code.replace(old, "cfg['model'],out,get,proc,gateway.process,port,token)").replace(prior.name, here.name)
(stage/'device.py').write_text(code)
shutil.copyfile(here/'business.py', stage/'business.py')
sys.path.insert(0, str(root))
from tools.serve_service import package

core = (Path(sys.argv[1])/'build/service').resolve(strict=True)/'engine'
workers = json.loads((core/'manifest.json').read_bytes())['live_workers']['files']
for key in package.LIVE_WORKERS:
    if not (stage/key).exists():
        shutil.copy2(core/key, stage/key)
    with (stage/key).open('rb') as f:
        assert hashlib.file_digest(f, 'sha256').hexdigest() == workers[key]
