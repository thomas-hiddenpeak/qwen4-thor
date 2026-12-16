from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import gzip,json,subprocess
w=Path(__file__).resolve().parent
p=w.parents[1]/'docs/evidence/serve-chat-save-memory-20261216/observation.json.gz'
live=json.loads(gzip.decompress(p.read_bytes()))['after']['business']
original=json.loads(next(q['body'] for q in live['requests'] if q['name']=='json-recovered'))
case=dict(model=original['model'],messages=original['messages'],id=original['request_id'],
          detail=live['wire']['json-detail'],absent=live['wire']['json-absent'])
paths=json.loads((w/'paths.json').read_bytes())
def run(label):
    loc=paths['sdks'][label]
    args=([loc,'-IB',w/'lost.py'] if label.startswith('python-') else [paths['node'],w/'lost.mjs',loc])
    result=subprocess.run(args,input=json.dumps(case),text=True,capture_output=True,timeout=25)
    (w/(label+'-lost.log')).write_text(result.stderr)
    result.check_returncode()
    obj=json.loads(result.stdout)
    assert obj['sdk']==label
    (w/(label+'-lost.json')).write_text(json.dumps(obj,indent=2)+'\n')
    return obj
with ThreadPoolExecutor(6) as pool:
    rows=list(pool.map(run,paths['sdks']))
(w/'disconnect.json').write_text(json.dumps(rows,indent=2)+'\n')
for row in rows:
    print(row['sdk'],len(row['rows']),row['rows'][0]['requests'])
