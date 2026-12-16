"""Creation receipt schemas must enforce the same original controls."""
import hashlib,json,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=next(p for p in HERE.parents if (p/'.git').exists())
sys.path[:0]=[str(HERE),str(ROOT)]
from schema import fixtures
from tools.serve_protocol.check_contract import Validator, load_validators, strict_json


def run(phase):
    reference=json.loads((HERE/'output-before.json').read_bytes())
    bundle=json.loads((ROOT/'docs/serve-openapi-bundle-v1.json').read_bytes())
    schema=bundle['paths']['/v1/chat/completions']['post']['requestBody']['content']['application/json']['schema']
    routes=load_validators()
    readers=dict(bundle=Validator(dict(components=bundle['components'],allOf=[schema])),openapi=routes['chat'])
    cases={}
    wrong=[]
    for name,fixture in fixtures():
        if not name.startswith('chat-'):continue
        prior=reference[name]
        assert hashlib.sha256(fixture['raw'].encode()).hexdigest()==prior['sha']
        raw=json.loads(fixture['raw'])
        assert not {'store','q4t_replay_only'} & raw.keys()
        data=dict(strict_json(fixture['raw']),store=True,q4t_replay_only=True)
        expected=prior['native']['accepted']
        checks={key:v.is_valid(data) for key,v in readers.items()}
        checks['preflight']=routes['preflight'].is_valid(dict(request=data))
        cases[name]=checks
        if checks!=dict(bundle=expected,openapi=expected,preflight=False):wrong.append(name)
    (HERE/('receipt-'+phase+'.json')).open('x').write(json.dumps(cases))
    print(len(cases),len(wrong),wrong[:4])
    if phase=='after':assert not wrong


if __name__=='__main__':run(sys.argv[1])
