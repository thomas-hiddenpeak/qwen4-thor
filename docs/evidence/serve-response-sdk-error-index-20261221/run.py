"""Replay CPU errors, a historical denial and a simulated capacity error."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
import cases

root,versions,source,out=map(Path,sys.argv[1:])
sdks=json.loads(versions.read_bytes())
assert sdks.keys()==cases.SDKS
rows=dict(cases.sample(json.loads(source.read_bytes())))
assert len(rows)==33


def run(pair):
    tag,path=pair
    command=([path,"-IB",here/"client.py",root] if tag.startswith("python-")
             else ["node",here/"client.mjs",root,path])
    proc=subprocess.run(command,input=json.dumps(rows),text=True,capture_output=True,timeout=60)
    if proc.returncode:
        print(tag,proc.stderr[-927:],flush=True)
        return tag,None
    record=json.loads(proc.stdout)
    assert record.pop("tag")==tag
    return tag,record


with ThreadPoolExecutor(3) as pool:
    data=dict(pool.map(run,sdks.items()))
assert all(data.values())
out.write_text(json.dumps(data,sort_keys=True))
print("Six SDKs, 330 operations")
