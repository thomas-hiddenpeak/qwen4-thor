"""Insert actual agent history into the parent and follow-up of the retained title query."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
BASE = HERE.parent/'serve-verified-project-title-20261223'


def cases(*, extended=True):
    source = runpy.run_path(str(BASE/'cases.py'))['cases']()
    seen = json.loads(gzip.decompress((HERE/'restart.json.gz').read_bytes()))
    http = {row['name']:row['body'] for row in seen['requests']}
    literal = http['restore-1']['definition']['request']['input'][1:4]
    stored = http['input-after-delete']['data'][1:4]
    assert literal[0]['id'] is None and 'id' not in literal[2]
    assert [x['type'] for x in stored] == ['multi_agent_call','message','multi_agent_call_output']
    assert 'logprobs' not in literal[1]['content'][0] and stored[1]['content'][0]['logprobs']==[]
    scenarios = {}
    for mode in ('get','key','ok'):
        for parent in (True,False):
            rules = ['success','page','child-page','result-page']
            if mode!='ok':
                rules += ['changed-action','foreign','second','split','missing','collision','bad-id']
            for rule in rules:
                s = deepcopy(source[mode+'/title/inherit'])
                data = [deepcopy(t) for page in s['pages'] for t in page['data']]
                items,saved = deepcopy(literal),deepcopy(stored)
                start,index = 0,len(s['before']['items'])
                template=s['fv']['definition']['request']
                if parent:
                    template=s['pv']['definition']['request']
                    if isinstance(template['input'],str):
                        template['input']=[dict(role='user',content=template['input'])]
                    start=index=1
                    s['before']['items'][index:index]=deepcopy(saved)
                if rule=='changed-action':
                    items[-1]['action']='send_message'
                if rule=='foreign':
                    items[1]['agent']['agent_name']='root/other'
                if rule=='second':
                    items.insert(2,dict(items[1],id='second'))
                if rule=='split':
                    items.insert(1,dict(role='developer',content='interrupt'))
                if rule=='missing':
                    items.pop()
                if rule=='collision':
                    items[0]['id']=items[1]['id']
                if rule=='bad-id':
                    items[2]['id']='bad id'
                offset=0
                if rule=='page':
                    saved[0]['arguments']='{}'
                if rule=='child-page':
                    offset=1
                    saved[1]['agent']['agent_name']='root/other'
                if rule=='result-page':
                    offset=2
                    saved[2]['output'][0]['text']='different'
                template['input'][start:start]=items
                data[index:index]=saved
                step=s['limit']
                s['failure_at']=2+(index+offset)//step
                s['pages']=[]
                for i in range(0,len(data),step):
                    block=data[i:i+step]
                    s['pages'].append(dict(object='list',data=block,first_id=block[0]['id'],
                                           last_id=block[-1]['id'],has_more=i+step<len(data)))
                s['budget']=len(s['pages'])
                s['calls']=1+s['budget']
                s['outcome']='ok' if rule=='success' else 'invalid'
                scenarios[mode+('/parent/' if parent else '/follow/')+rule]=s
    return scenarios
