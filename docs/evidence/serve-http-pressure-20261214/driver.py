from pathlib import Path
import subprocess,sys,os,hashlib,json
stage=Path(__file__).resolve().parent
out=Path(sys.argv[1]).resolve()
assert 'Q4T_MANAGED_LEASE_FD' in os.environ
records={}
for name in ('pressure-before','pressure-after','lifecycle'):
    program=stage/name
    result=subprocess.run([program],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=28)
    records[name]=dict(sha256=hashlib.sha256(program.read_bytes()).hexdigest(),returncode=result.returncode)
    (out.parent/(name+'.log')).write_bytes(result.stdout)
    print(name,result.returncode,flush=True)
(out.parent/'probes.json').write_text(json.dumps(records,indent=2)+'\n')
assert [v['returncode'] for v in records.values()]==[1,0,0]
os.execv(sys.executable,[sys.executable,'-IB',str(stage/'device.py'),str(out)])
