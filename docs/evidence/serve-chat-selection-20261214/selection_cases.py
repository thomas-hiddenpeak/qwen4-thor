"""Keep all original server bytes. Only change the request controls."""
from base64 import b64decode
from copy import deepcopy
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DATA = HERE.parent/'serve-legacy-strict-20261214/http.json.gz'


def cases():
    rows = {r['name']:r for r in json.loads(gzip.decompress(DATA.read_bytes()))['exchanges']}
    source = {k:json.loads(b64decode(row['request'])) for k,row in rows.items()}
    items = {}
    def add(name, body, expected):
        tag = name.split('/')[0]
        items[name] = dict(wire=tag, request=body, expected=expected)

    modern = source['migrate']
    tools = modern['tools']
    ref, other = [dict(type='function', function=dict(name=t['function']['name'])) for t in tools]
    policy = lambda mode, entries: dict(type='allowed_tools', allowed_tools=dict(mode=mode, tools=entries))
    for tag in source:
        add(tag+'/actual',source[tag],True)
    for tag in ['json','stream']:
        base = {k:v for k,v in source[tag].items() if k not in ('functions','function_call')}
        fn = source[tag]['functions'][0]
        add(tag+'/auto',dict(source[tag],function_call='auto'),True)
        add(tag+'/none',dict(source[tag],function_call='none'),False)
        add(tag+'/undeclared',base,False)
        add(tag+'/modern',dict(base,tools=[dict(type='function',function=fn)]),False)
        add(tag+'/named',dict(source[tag],functions=[fn,other['function']],
                              function_call=other['function']),False)
    for label, change, accepted in [
        ('serial',dict(parallel_tool_calls=False),False),
        ('none',dict(tool_choice='none'),False),
        ('wrong-name',dict(tool_choice=other),False),
        ('named-twice',dict(tool_choice=ref),False),
        ('undeclared',dict(tools=[other], tool_choice='auto'),False),
        ('other-type',dict(tools=[dict(type='custom',custom=ref['function'])],tool_choice='auto'),False),
        ('allowed-excludes',dict(tool_choice=policy('required',[other])),False),
        ('allowed-empty',dict(tool_choice=policy('auto',[])),False),
        ('required',dict(tool_choice='required'),True),
        ('auto',dict(tool_choice='auto'),True),
        ('allowed-auto',dict(tool_choice=policy('auto',[ref])),True),
    ]:
        add('migrate/'+label,dict(modern,**change),accepted)
    body = deepcopy(modern)
    del body['tools'],body['tool_choice']
    add('migrate/no-controls',body,False)
    add('migrate/legacy',dict(body,functions=[t['function'] for t in tools],parallel_tool_calls=False),False)
    for label, control in [('required','required'),('named',ref),('allowed',policy('required',[ref])),
                           ('auto','auto'),('none','none')]:
        add('both/'+label,dict(source['both'],tools=tools,tool_choice=control),label in ('auto','none'))
    add('answer/named',dict(source['answer'],function_call=ref['function']),False)
    return rows,items


if __name__ == '__main__':
    print(json.dumps(cases(),ensure_ascii=False))
