from pathlib import Path
import json,shutil,sys,subprocess
w=Path(__file__).resolve().parent
inp=w/'objects'
out=w/'same'
if not out.exists():shutil.copytree(inp,out)
data=json.loads(next(inp.glob('*.vector_store_batch.*.json')).read_bytes())['record']['data']['batch']
src=(w/'probe.cpp').read_text()
src=src[:src.index('  auto dense=')]+'''  const std::string root=argv[2],batch=argv[3];
'''+src[src.index('  auto budget='):]
src=src.replace('argc!=2','argc!=4').replace('1,16','1,2,14,15,16,17,20').replace('uint64_t) { ++probes;', 'uint64_t bytes) { std::fprintf(stderr,"claim %lu\\n",bytes); ++probes;')
(w/'pressure.cpp').write_text(src)
subprocess.run([sys.executable,'-IB',w/'link.py','pressure'],check=True)
with (w/'pressure.txt').open('w') as output,(w/'claims.log').open('w') as errors:
    subprocess.run([w/'pressure',out,data['vector_store_id'],data['id']],stdout=output,stderr=errors,check=True)
