from pathlib import Path
import json,shutil,sys,subprocess
w=Path(__file__).resolve().parent
inp=w/'objects'
out=w/'stable'
shutil.copytree(inp,out)
data=json.loads(next(inp.glob('*.vector_store_batch.*.json')).read_bytes())['record']['data']['batch']
subprocess.run([sys.executable,'-IB',w/'link.py','settle'],check=True)
with (w/'settle.txt').open('w') as output,(w/'stable-claims.log').open('w') as errors:
    subprocess.run([w/'settle',out,data['vector_store_id'],data['id']],stdout=output,stderr=errors,check=True)
