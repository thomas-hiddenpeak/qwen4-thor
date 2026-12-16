"""Count decisions for each schema and capture exact companion errors."""
import gzip, json, hashlib, subprocess, sys
from pathlib import Path
d = Path(__file__).resolve().parent
sys.path.insert(0,str(d))
from timeline import inputs, page, raw
from tools.serve_protocol.check_contract import Validator, strict_json
from tools.serve_chat_storage.python_client import stored_messages_validator
from tools.ci.selected_unit import schema_versions_match
from jsonschema import Draft202012Validator

def leaves(err):
    if not err.context:
        path = ''.join(f'[{p}]' if type(p) is int else '.'+p for p in err.absolute_path).lstrip('.')
        yield path, err.validator
    for child in err.context:
        yield from leaves(child)

def check(data):
    assert schema_versions_match()
    values={key:strict_json(doc) for key,doc in raw().items()}
    report={}
    for name, schema, convert in inputs():
        for kind,cls in [('companion',Validator),('standard',Draft202012Validator)]:
            results=report[kind+'-'+name]={}
            validator=cls(schema)
            for k,v in values.items():
                errors=[pair for err in validator.iter_errors(convert(v)) for pair in leaves(err)]
                results[k]=dict(valid=not errors,paths=sorted({p for p,key in errors if str(key).startswith('x-q4t-')}))
            mismatches=[k for k,entry in results.items() if entry['valid'] != ('error' not in data[k])]
            print(kind,name,len(mismatches),mismatches[:10])
    helper=stored_messages_validator()
    helper_results={k:helper.is_valid(page(v)) for k,v in values.items()}
    assert helper_results=={k:v["valid"] for k,v in report["companion-application"].items()}
    report["python-helper"]=helper_results
    return report

if __name__=='__main__':
    phase=sys.argv[1]
    requests=raw()
    content=('\n'.join(requests.values())+'\n').encode()
    digest=hashlib.sha256(content).hexdigest()
    target=d/'native.json.gz'
    if phase=='before':
        assert not target.exists()
        p=subprocess.run([d/'probe'],input=content,capture_output=True,check=True,timeout=20)
        assert not p.stderr
        data=dict(zip(requests,map(json.loads,p.stdout.splitlines()),strict=True))
        target.write_bytes(gzip.compress(json.dumps(dict(input_sha256=digest,results=data),sort_keys=True).encode(),mtime=0))
    archived=json.loads(gzip.decompress(target.read_bytes()))
    assert archived['input_sha256']==digest
    data=archived['results']
    print('Native',len(data),[k for k,r in data.items() if 'error' not in r])
    report=check(data)
    with (d/(phase+'.json')).open('x') as f:
        json.dump(report,f,sort_keys=True)
