"""Compare the same request on the original planner and published request validators."""
from pathlib import Path
import sys,json,subprocess,tempfile
from hashlib import sha256
from collections import Counter
here=Path(__file__).resolve().parent
root=here.parents[2]
w=root/'build'/here.name
sys.path[:0]=[str(here),str(root)]
from cases import cases,identity
rows=dict(cases())
assert len(rows)==len(list(cases()))
phase=sys.argv[1]
if phase=='native':
    assert sha256((w/'probe').read_bytes()).hexdigest()==json.loads((w/'link.json').read_bytes())['probe_sha256']
    inputs={f'{route}/{key}':dict(body=row,beta=False,count=route=='input_tokens')
            for route in ('responses','input_tokens') for key,row in rows.items()}
    with tempfile.TemporaryDirectory(dir=w) as tmp:
        job=subprocess.run([w/'probe',Path(tmp)/'objects'],
            input=''.join(json.dumps(r)+'\n' for r in inputs.values()),
            text=True,capture_output=True,check=True,timeout=90)
    result={key:dict(request=identity(row['body']),**json.loads(out))
            for (key,row),out in zip(inputs.items(),job.stdout.splitlines(),strict=True)}
    (w/'native.json').open('x').write(json.dumps(result))
    print('native',Counter(r['status'] for r in result.values()))
    for key,r in result.items():
        if key.startswith('responses/') and not r['accepted']:print(key[10:],r['param'],r['message'][:50])
else:
    from tools.serve_protocol.check_contract import load_validators,Validator
    app=json.loads((root/'docs/serve-application-v1.schema.json').read_bytes())
    native=json.loads((w/'native.json').read_bytes())
    validators=load_validators()
    results={}
    for endpoint,kind in [('responses','response_create'),('input_tokens','input_tokens_request')]:
        normal=validators[endpoint]
        agent=Validator({'$ref':'#/$defs/agent_history_'+kind,'$defs':app['$defs']})
        for key,row in rows.items():
            name=endpoint+'/'+key
            expected=native[name]
            assert identity(row)==expected['request']
            results[name]=dict(public=normal.is_valid(row),agent=agent.is_valid(row))
            assert identity(row)==expected['request']
            if endpoint=='responses' and set(results[name].values())!={expected['accepted']}:
                print(key,expected['status'],expected['param'],results[name],flush=True)
    (w/(phase+'.json')).open('x').write(json.dumps(results))
    print('decisions',Counter((native[k]['accepted'],v) for k,row in results.items() for v in row.values()))
