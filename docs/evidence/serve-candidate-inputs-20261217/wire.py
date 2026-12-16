"""Use each SDK's observed field order, including numeric-looking keys."""
from pathlib import Path
import json,sys,hashlib,subprocess
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from matrix import fixtures
from sdk import requests,check
aliases=['chat-bias-alias','completion-bias-alias']


def load(name):
    return json.loads((HERE/name).read_bytes())


def encode(body):
    return json.dumps(body,ensure_ascii=False,separators=(',',':'))


def bind(data,prior):
    extra={}
    clients={}
    originals=dict(fixtures())
    for key,version in data.items():
        clients[key]={}
        for name,item in version['cases'].items():
            raw=encode(item['body'])
            identity=hashlib.sha256(raw.encode()).hexdigest()
            clients[key][name]=identity
            if raw!=originals[name]['raw']:
                extra[identity]=dict(originals[name],raw=raw)
            else:
                assert identity==prior[name]['sha']
    return extra,clients


def compare(data,prior,results,clients):
    changed=[]
    for key,version in data.items():
        for name,item in version['cases'].items():
            identity=clients[key][name]
            actual=results.get(identity,prior[name]['native'])
            assert not actual['accepted']
            error=actual['response']['error']
            assert item['code']==error['code']
            if item['param']!=error['param']:
                changed.append((key,name,item['param'],error['param']))
    return changed


def main():
    d=load('sdk-verified.json')
    prior=load('after.json')
    cases=requests(prior)
    check(d,cases)
    extra,clients=bind(d,prior)
    if not (HERE/'sdk-native.json').exists():
        assert hashlib.sha256((HERE/'probe').read_bytes()).hexdigest()==load('probe-build.json')['sha256']
        res=subprocess.run([HERE/'probe'],input=''.join(json.dumps(f)+'\n' for f in extra.values()),
                           capture_output=True,text=True,check=True,timeout=30)
        assert not res.stderr
        results=dict(zip(extra,map(json.loads,res.stdout.splitlines()),strict=True))
        (HERE/'sdk-native.json').write_text(json.dumps(dict(inputs=extra,results=results,clients=clients),ensure_ascii=False))
    results=load('sdk-native.json')['results']
    diff=compare(d,prior,results,clients)
    print('additional native ordered inputs',len(extra),'param mismatches',diff,flush=True)
    assert len(diff)==4 and all(key.startswith('node-') and name in aliases for key,name,_,_ in diff)
    plan=json.loads(Path(sys.argv[1]).read_bytes())
    corrections={}
    for key,version in d.items():
        if not key.startswith('node-'):continue
        batch={name:dict(cases[name],error=results[clients[key][name]]['response']) for name in aliases}
        output=json.loads(subprocess.check_output([plan['node'],HERE/'request.mjs',plan['sdks'][key]],
            input=json.dumps(batch),text=True,timeout=25))
        assert output['version']==key and set(output['cases'])==set(aliases)
        corrections[key]=output
        version['cases'].update(output['cases'])
    assert bind(d,prior)==(extra,clients)
    assert not compare(d,prior,results,clients)
    with (HERE/'sdk-corrections.json').open('x') as f:json.dump(corrections,f)
    print('4 affected POSTs verified, all 84 request/error matches')


if __name__=='__main__':main()
