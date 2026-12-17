"""Check the Python transport's own query defaults on all four write lookups."""
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
previous = next(p for p in here.parents if (p/'docs/evidence').is_dir())/'docs/evidence/serve-client-control-receipts-20261218'
sys.path.insert(0, str(previous))
from cases import fixtures

plan = json.loads(Path(sys.argv[1]).read_bytes())
client, out = (Path(name).resolve() for name in sys.argv[2:4])
clean = sys.argv[4:] == ['clean']
assert clean or len(sys.argv)==4
out.mkdir(exist_ok=True)
driver = (previous/'targets.py').read_text().replace(
    "('plain', 'defaults', 'base_query')", "('transport',)").replace(
    'transport=httpx.MockTransport(send)', "transport=httpx.MockTransport(send), params={'extra':'1'}")
assert driver.count("params={'extra'")==2 and "('transport',)" in driver
if clean:
    driver = driver.replace("('transport',)", "('plain',)").replace("params={'extra':'1'}", "params={}")
for name, exe in plan['sdks'].items():
    if name.startswith('python-'):
        with (out/(name+'.json')).open('xb') as dst, (out/(name+'.log')).open('xb') as err:
            job = subprocess.run([exe, '-IB', '-c', driver, client], input=json.dumps(fixtures()).encode(),
                                 stdout=dst, stderr=err, timeout=60, check=True)
            print(name, job.returncode, flush=True)
