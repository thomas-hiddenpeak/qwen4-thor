"""Use the accepted native tool contract worker and the two submitted write schemas."""
from collections import Counter
from pathlib import Path
from hashlib import sha256
import gzip
import json
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from corpus import inputs, identity, work, root, invocation
routes = ('conversation_create','conversation_items_create')


def submit(rows):
    binary = work.parent/invocation.name/'disk'
    linked = json.load(gzip.open(invocation/'unit.json.gz'))['link']
    assert sha256(binary.read_bytes()).hexdigest() == linked['disk_sha256']
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        with subprocess.Popen([binary,Path(tmp)/'objects'],stdin=-1,stdout=-1,text=True) as proc:
            def post(path,body):
                print(json.dumps(dict(op='POST',path=path,body=body)),file=proc.stdin,flush=True)
                return json.loads(proc.stdout.readline())
            for key,body in rows.items():
                url='/v1/conversations'
                blank=post(url,{})
                assert blank['status']==200
                for route,target in zip(routes,(url,url+'/'+blank['value']['id']+'/items'),strict=True):
                    row=post(target,body)
                    assert row['status'] in (200,400), (key,route,row)
                    yield route+'/'+key,dict(request=identity(body),accepted=row['status']==200,
                         code=row['code'],status=row['status'],param=row['value'].get('param',''),message=row['message'])
            proc.stdin.close()
            assert proc.wait(timeout=8)==0


def validate(rows, *, via_spec=False):
    from tools.serve_protocol.check_contract import Validator, load_validators
    definitions=json.loads((root/'docs/serve-application-v1.schema.json').read_bytes())['$defs']
    checks = load_validators() if via_spec else {
        r:Validator({'$ref':'#/$defs/'+r,'$defs':definitions}) for r in routes}
    for key, body in rows.items():
        before = identity(body)
        for route in routes:
            error = next(checks[route].iter_errors(body), None)
            assert before == identity(body)
            yield route+'/'+key,dict(request=before,accepted=error is None,
                 path=list(error.absolute_path) if error is not None else [])


if __name__=='__main__':
    phase = sys.argv[1]
    rows=inputs()
    print(len(rows),'bodies',flush=True)
    current=dict(submit(rows) if phase=='native' else validate(rows,via_spec=phase=='openapi'))
    with (work/(phase+'.json')).open('x') as f:
        json.dump(current,f)
    print(Counter(x['accepted'] for x in current.values()))
    if phase!='native' and (work/'native.json').exists():
        native=json.loads((work/'native.json').read_bytes())
        for k,r in native.items():
            if current[k]['accepted']!=r['accepted'] and k.startswith(routes[0]+'/'):
                print(k.split('/',1)[1],r['status'],r['param'],r['message'][:65],current[k]['path'])
