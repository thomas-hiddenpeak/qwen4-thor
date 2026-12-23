import json,sys,subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sdk, schema, evidence, target = map(Path,sys.argv[1:])
local = Path(__file__).resolve().parent
def single(pair):
    k,v=pair
    raw = subprocess.check_output([v,'-IB',local/'replay.py',Path.cwd(),schema,evidence],timeout=45)
    result=json.loads(raw)
    assert k=='python-'+result['version']
    return k,result
with ThreadPoolExecutor(max_workers=4) as t:
    results=dict(t.map(single, [i for i in json.loads(sdk.read_bytes()).items() if i[0].startswith('python-')]))
assert len(results)==4
target.write_text(json.dumps(results,indent=2)+'\n')
sample = next(iter(results.values()))['sync']
print(len(results),'versions')
assert all(row[mode]==sample for row in results.values() for mode in ('sync','async')),results
print(sample)
