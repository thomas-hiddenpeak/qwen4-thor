"""Mutate only the selected wire tokens in recorded envelopes."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parent
GET = EVIDENCE/'serve-response-wire-20261220'
EVENTS = EVIDENCE/'serve-sse-wire-20261220'
PROJECT = EVIDENCE/'serve-tool-result-builder-20261221'
PAGES = EVIDENCE/'serve-conversation-public-shapes-20261218/native.json.gz'


def variants(limit):
    yield 'match', float(limit), str(limit) + '.0', True
    yield 'integer', float(limit), str(limit), True
    yield 'exponent', float(limit), str(limit * 10) + 'e-1', True
    yield 'rounded', float(limit), str(limit) + '.00000000000000001', False
    yield 'changed', float(limit), str(limit) + '.125', False
    yield 'underflow', 0.0, '1e-400', False
    yield 'fraction', 0.1, '1e-1', True
    yield 'zero', 0.0, '-0.0', True
    yield 'large', 9007199254740993, '9007199254740993', 'python'
    yield 'equivalent', 1e23, str(10**23), True
    yield 'binary', 1e23, str(int(1e23)), False
    yield 'boolean', 1, 'true', False
    yield 'overflow', 0, '1e400', False


def wire(obj, number):
    text = json.dumps(obj, separators=(',',':'))
    assert text.count('"@number@"') == 1
    return text.replace('"@number@"',number)


def fixture():
    base = runpy.run_path(str(GET/'cases.py'))['fixtures'](EVIDENCE)
    events = runpy.run_path(str(EVENTS/'cases.py'))['fixtures'](EVIDENCE)
    project = runpy.run_path(str(PROJECT/'cases.py'))['cases']()['release-794']
    caps = deepcopy(events['capabilities'])
    caps['application_state'] = dict(stored_write_receipts=dict(
        header='Idempotency-Key',match='same_client_key_target_and_body',
        post_paths=['/v1/conversations/{conversation_id}/items'],
        lookup_field='q4t_replay_only',lookup_value=True,missing_receipt='stored_write_outcome_unknown'))
    rows = []

    def add(name, action, req, rid, beta, payload, expected, **fields):
        rows.append(dict(name=name,action=action,request=req,id=rid,beta=beta,raw=payload,valid=expected,**fields))

    def declared(family, bound, value):
        if family=='text':
            return dict(text=dict(format=dict(type='json_schema',name='answer',strict=True,schema=dict(
                type='object',properties=dict(n={'type':'integer',bound:value}),
                required=['n'],additionalProperties=False))))
        fn = dict(type='function',name='read',strict=True,parameters=dict(
            type='object',properties={},required=[],additionalProperties=False))
        if family=='parameter':
            fn['parameters'].update(properties=dict(x={'type':'number',bound:value}),required=['x'])
        else:
            fn['output_schema'] = {'type':'number',bound:value}
        return dict(tools=[dict(type='namespace',name='docs',description='Tools',tools=[fn])
                           if family=='namespace' else fn])

    for source in base['rows'] + events['rows']:
        if not source['name'].endswith('/original') or source['action']=='conversation':
            continue
        action, rid, beta = (source[k] for k in ('action','id','beta'))
        stream = action in ('stream','resume')
        for family in ('output','parameter','namespace','text'):
            for label, value, token, ok in variants(42):
                bound = 'maximum' if label in ('large','equivalent','binary') else 'minimum'
                req = dict(source['request'], **declared(family,bound,value))
                def change(response):
                    terminal = response['status']=='completed'
                    response.update(declared(family,bound,'@number@' if terminal else value))
                    if terminal and family=='text':
                        response['output'][0]['content'][0]['text']='{"n":42}'
                        if 'output_text' in response:
                            response['output_text']='{"n":42}'
                    return terminal
                if not stream:
                    obj = json.loads(source['raw'])
                    assert change(obj)
                    payload = wire(obj,token)
                else:
                    lines = []
                    for line in source['raw'].split('\r\n'):
                        if line.startswith('data: {'):
                            obj = json.loads(line[6:])
                            terminal = 'response' in obj and change(obj['response'])
                            if family=='text' and 'response' not in obj:
                                if 'delta' in obj:
                                    obj['delta']='{"n":4' if obj['delta']=='4' else '2}'
                                if 'text' in obj:
                                    obj['text']='{"n":42}'
                                if 'part' in obj and obj['part']['text']:
                                    obj['part']['text']='{"n":42}'
                                if 'item' in obj and obj['item']['content']:
                                    obj['item']['content'][0]['text']='{"n":42}'
                            line = 'data: '+(wire(obj,token) if terminal else json.dumps(obj))
                        lines.append(line)
                    payload = '\r\n'.join(lines)
                add(source['name'].split('/')[0]+'/'+family+'/'+label,action,req,rid,beta,payload,ok,
                    position=source.get('position'),structured=family=='text')

    for beta in (False,True):
        for label,value,token,ok in variants(794):
            req,reply = (deepcopy(project[k]) for k in ('request','resource'))
            bound = 'maximum' if label in ('large','equivalent','binary') else 'minimum'
            for body,number in ((req,value),(reply,'@number@')):
                body['tools'][0]['output_schema']['properties']['publication_revision'][bound]=number
            add(('beta-' if beta else '')+'release/'+label,'retrieve',req,reply['id'],beta,
                wire(reply,token),ok,results=project['results'],items=project['expected'])

    pages = json.load(gzip.open(PAGES))
    for group, case in [('native','conversation_item_9_valid'),('native','conversation_item_10_valid'),
                        ('corrected','function')]:
        actual = next(r for r in pages[group] if r['label']==case+'/replay')
        assert actual['status']==200 and actual['body']['q4t_replay_only']
        req = dict(items=actual['body']['items'])
        for label,value,token,ok in variants(17):
            page = deepcopy(actual['reply'])
            item, = page['data']
            family = item['type']
            def set_number(row,number):
                if family=='tool_search_call':
                    row['arguments']['arbitrary'][0]=number
                elif family=='tool_search_output':
                    row.update(declared('output','minimum',number))
                else:
                    row['tools'][0]['parameters']['properties']['x']['minimum']=number
            saved = deepcopy(item)
            set_number(item,'@number@')
            set_number(saved,value)
            add('append/'+family+'/'+label,'append',req,item['id'],False,wire(page,token),ok,
                target=actual['target'],saved=[saved])
    assert len(rows)==len({r['name'] for r in rows})
    return dict(rows=rows,capabilities=caps)
