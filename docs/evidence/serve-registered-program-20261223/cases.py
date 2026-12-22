"""Recombine previously captured, public project-document history. Never execute a program."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import tarfile

BASE = Path(__file__).resolve().parent.parent / 'serve-verified-project-title-20261223'


def programs():
    result = {}
    with tarfile.open(BASE.parent/'serve-programmatic-business-20261113'/'original.tar.gz') as archive:
        def read(name):
            data = archive.extractfile(name).read()
            if data.startswith(b'{'):
                return json.loads(data)
            frames = [json.loads(r[5:]) for r in data.splitlines() if r.startswith(b'data: {')]
            return frames[-1]['response']
        for k in ('function','custom'):
            parent, child = read(k+'.wire')['output']
            output, = read(k+'-answer.request.json')['request']['input']
            end, answer = read(k+'-get.wire')['output']
            assert parent['type']=='program' and end['type']=='program_output'
            assert end['call_id']==parent['call_id']==child['caller']['caller_id']==output['caller']['caller_id']
            assert child['call_id']==output['call_id'] and child['type']+'_output'==output['type']
            assert end['status']=='completed' and answer['role']=='assistant'
            result[k]=[parent,child,output,end]
        parent, end, answer = read('local-program.wire')['output']
        assert parent['call_id']==end['call_id'] and end['status']=='completed'
        result['local']=[parent,end]
    return result


def agents():
    ident = dict(call_id='call_agent',agent=dict(agent_name='main'),action='wait_agent')
    call = dict(ident,type='multi_agent_call',id='agent_a',arguments='{"target":"main/reader"}')
    part = dict(type='output_text',text='{"agent_name":"main/reader","parent":"main","status":"interrupted"}')
    result = dict(ident,type='multi_agent_call_output',id='agent_b',output=[part])
    return [call,result]


def public(rows):
    stored = deepcopy(rows)
    for row in stored:
        if row['type'].startswith(('function_call','custom_tool_call')):
            row.setdefault('status','completed')
            row.setdefault('id','stored_program_result')
    return stored


def cases(*, extended=True):
    prior = runpy.run_path(str(BASE/'cases.py'))['cases']()
    groups = programs()
    groups['agent'] = agents()
    if extended:
        captured = json.loads(Path(__file__).with_name('agent-items.json').read_bytes())
        groups['native'] = [t for t in captured if t['type'].startswith('multi_agent_')]
        assert len(groups['native'])==2 and 'agent' not in groups['native'][1]
    scenarios = {}
    for mode in ('get','key','ok'):
        for family,record in groups.items():
            agent = family in ('agent','native')
            rules = ['agent-parent','agent-follow'] if agent else ['parent','follow','reference']
            if extended:
                rules += ['page','target','late','duplicate','collision','invalid']
                if family in ('custom','function'):
                    rules += ['caller','owner','orphan','missing','child-page','mixed','cross','action-status']
                if family=='function':
                    rules += ['implicit','implicit-null','other-owner','ambiguous','invalid-arguments','stored-child']
                if agent:
                    rules += ['action','changed-agent','literal']
                else:
                    rules += ['result-page','incomplete']
            for rule in rules:
                if mode=='ok' and (not extended or rule not in ('parent','follow','reference','page','agent-follow','agent-parent')):
                    continue
                s = deepcopy(prior[mode+'/title/inherit'])
                items = deepcopy(record)
                if rule=='incomplete':
                    items[-1]['status']='incomplete'
                if rule=='target':
                    items[-1]['call_id']='foreign'
                if rule=='late':
                    items = items[::-1]
                if rule=='duplicate':
                    items.append(dict(items[-1],id='repeated'))
                if rule=='collision':
                    items[0]['call_id']=items[-1]['call_id']=next(
                        t['call_id'] for t in s['before']['items'] if t['type']=='function_call')
                if rule=='invalid':
                    if agent:
                        items[0]['arguments']='[]'
                    else:
                        items[0]['fingerprint']=''
                if rule=='action':
                    items[-1]['action']='send_message'
                if rule=='owner':
                    items[1]['caller']=dict(type='program',caller_id='foreign')
                if rule=='caller':
                    items[2]['caller']=dict(type='program',caller_id='foreign')
                if rule=='orphan':
                    del items[1]
                if rule=='missing':
                    del items[2]
                if rule=='cross':
                    items[1]['call_id']=items[2]['call_id']=items[0]['call_id']
                if rule=='action-status':
                    items[1]['status']='incomplete'
                saved = public(items)
                if rule=='invalid-arguments':
                    items[1]['arguments']='[]'
                if rule in ('implicit','implicit-null','other-owner','ambiguous','stored-child'):
                    result = items[2]
                    if rule=='implicit-null':
                        result['call_id']=None
                    else:
                        result.pop('call_id')
                    if rule=='stored-child':
                        result['id']=saved[2]['id']
                    if rule in ('other-owner','ambiguous'):
                        other = dict(items[1],id='other_invocation',call_id='other')
                        extra = dict(saved[2],id='other_result',call_id='other')
                        if rule=='other-owner':
                            other.pop('caller')
                            extra.pop('caller')
                        items[2:2]=[deepcopy(other)]
                        saved[2:2]=[deepcopy(other)]
                        items[4:4]=[deepcopy(extra)]
                        saved[4:4]=[deepcopy(extra)]
                data = [deepcopy(t) for page in s['pages'] for t in page['data']]
                index = len(s['before']['items'])
                start = 0
                template = s['fv']['definition']['request']
                parent = rule in ('parent','agent-parent')
                if parent:
                    template=s['pv']['definition']['request']
                    if isinstance(template['input'],str):
                        template['input']=[dict(role='user',content=template['input'])]
                    start = index = 1
                    s['before']['items'][index:index]=deepcopy(saved)
                if rule in ('reference','mixed') or agent and rule!='literal':
                    originals=deepcopy(saved)
                    if rule=='mixed':
                        originals=[originals[1]]
                        items[1]=dict(type='item_reference',id=items[1]['id'])
                    else:
                        items=[dict(type='item_reference',id=t['id']) for t in originals]
                    if parent:
                        s['source']['history']=dict(referenced_items=originals)
                    else:
                        s['promptItems']=originals
                offset=0
                if rule=='changed-agent':
                    offset=1
                    saved[1]['agent']=dict(agent_name='foreign')
                if rule=='page':
                    if agent:
                        saved[0]['arguments']='{"target":"changed"}'
                    else:
                        saved[0]['code']='text(41)'
                if rule=='result-page':
                    offset=len(saved)-1
                    saved[offset]['result']='another result'
                if rule=='child-page':
                    offset=2
                    saved[offset]['caller']=dict(type='program',caller_id='other')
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
                s['outcome']='ok' if rule in ('parent','follow','reference','incomplete','agent-parent','agent-follow','implicit','implicit-null','other-owner') else 'invalid'
                scenarios[mode+'/'+family+'/'+rule]=s
    return scenarios
