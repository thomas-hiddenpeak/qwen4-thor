"""Reconcile current schemas, supplied history, imported call contracts and the previous corpus."""
from collections import Counter
from pathlib import Path
import gzip
import json
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from corpus import direct, discovery, inputs, work, root, identity, bodies, project
sys.path.insert(0,str(here))
from imports import samples
from tools.serve_protocol.check_contract import Validator, ValidationError, load_validators, strict_json
from tools.serve_protocol.response_tools import validate_stored_results

def attempt(check, body, **context):
    before = identity(body)
    request = strict_json(json.dumps(body))
    try:
        check.validate(request)
        if context:
            assert validate_stored_results(request, **context)
    except ValidationError as error:
        if error.validator == "anyOf":
            error, = (e for e in error.context if e.validator == "x-q4t-conversation-tools")
        return dict(request=before,accepted=False,path=list(error.absolute_path))
    assert before == identity(body)
    return dict(request=before,accepted=True,path=[])


def check_all():
    checks = load_validators()
    app = json.loads((root/'docs/serve-application-v1.schema.json').read_bytes())['$defs']
    def ref(name):
        return Validator({'$ref':'#/$defs/'+name,'$defs':app})
    old = json.load(gzip.open(direct/'observations.json.gz'))
    observations={}
    def log(group, key, actual, expected):
        observations.setdefault(group,{})[key]=actual
        if actual['accepted'] != expected['accepted']:
            print('delta',group,key,actual['path'],expected.get('param',''))
    rows=inputs()
    for key,r in json.loads((work/'native.json').read_bytes()).items():
        route,k=key.split('/',1)
        body=rows[k]
        log('snapshot',key,attempt(checks[route],body,history=[]),r)
        log('bare',key,attempt(ref(route),body),r)
    imp=json.loads((work/'imports.json').read_bytes())
    for key,prior,body in samples():
        route=key.split('/')[0]
        call=prior['items'][-1]
        node=prior['items'][0]['tools'][0]['output_schema'] if len(prior['items'])>1 else None
        log('bound',key,attempt(checks[route],body,history=[],bindings=[(call,node)]),imp[key])
        observations.setdefault('unbound',{})[key]=attempt(checks[route],body)
        assert validate_stored_results(body,history=[]) is False
    for group,rows,expected in [('original',bodies(),old['native']),('project',project(),old['project-native'])]:
        for key,r in expected.items():
            mode,op,k=key.split('/',2)
            kind='response_create' if op=='create' else 'input_tokens_request'
            body=rows[k]
            context={}
            if group=='project':
                call=next(row for row in body['input'] if row.get('type')=='function_call')
                node=None if k.endswith('changed') else body['tools'][0]['tools'][0]['output_schema']
                context=dict(history=[],bindings=[(call,node)])
            check=ref(('agent_history_' if mode=='agent' else '')+kind)
            log(group,key,attempt(check,body,**context),r)
    for group,table in observations.items():
        print(group,Counter(r['accepted'] for r in table.values()))
    with (work/(sys.argv[1]+'.json')).open('x') as f:json.dump(observations,f)


if __name__=='__main__':check_all()
