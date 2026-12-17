"""Confirm archival acceptance grants no execution authority to unverified children."""
from pathlib import Path
from hashlib import sha256
import gzip
import json
import subprocess
import sys
import tempfile

here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from programs import cases
from corpus import identity, work, invocation


def qualify():
    binary=work.parent/invocation.name/'disk'
    assert sha256(binary.read_bytes()).hexdigest()==json.load(gzip.open(invocation/'unit.json.gz'))['link']['disk_sha256']
    prior=json.loads((work/'program-native.json').read_bytes())
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        with subprocess.Popen([binary,Path(tmp)/'objects'],stdin=-1,stdout=-1,text=True) as proc:
            def task(op,body):
                print(json.dumps(dict(op=op,path='/v1/conversations',body=body)),file=proc.stdin,flush=True)
                return json.loads(proc.stdout.readline())
            for key,body in cases():
                if not prior['conversation_create/'+key]['accepted']:continue
                created=task('POST',body)
                assert created['status']==200
                request=dict(conversation=created['value']['id'],input='continue')
                row=task('resume',request)
                yield key,dict(request=identity(body),status=row['status'],code=row['code'],message=row['message'],
                    param=(row['value'] or {}).get('param',''))
            proc.stdin.close()
            assert proc.wait(timeout=8)==0


if __name__=='__main__':
    data=dict(qualify())
    with (work/'program-resume.json').open('x') as f:json.dump(data,f)
    for k,r in data.items():print(k,r['status'],r['code'],r['message'][:56])
