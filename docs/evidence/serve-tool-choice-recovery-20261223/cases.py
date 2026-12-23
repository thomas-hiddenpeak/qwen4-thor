"""Direct parent and follow-up choices against locally bound project tools."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'


def plain(sample):
    src = sample['source']
    request, body = src['request'], sample['body']
    before = sample['before']['items']
    data = [row for page in sample['pages'] for row in page['data']]
    def rendered(item):
        return dict(role='user',content=deepcopy(item['content']))
    request['input'] = [rendered(before[0]), dict(role='user',content=request['input'])]
    del data[len(before)]
    sample['pages'] = []
    for i in range(0,len(data),sample['limit']):
        page=data[i:i+sample['limit']]
        sample['pages'].append(dict(object='list',data=page,first_id=page[0]['id'],last_id=page[-1]['id'],
                                    has_more=i+len(page)<len(data)))
    sample['budget']=len(sample['pages'])
    sample['calls']=1+sample['budget']
    del sample['pv'],sample['fv'],src['resource']['prompt'],request['prompt'],body['prompt']
    if sample['mode'] == 'resume':
        events = [json.loads(chunk.split('data: ',1)[1]) for chunk in sample['reply'].split('\r\n\r\n') if chunk]
        for event in [*events,*sample['prefix']]:
            if 'response' in event:
                event['response'].pop('prompt',None)
        sample['reply'] = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in events)
    else:
        del sample['reply']['prompt']
    return sample


READ = dict(type='function',name='read_release_number')
MCP = dict(type='mcp',server_label='project',name='read_project_record')
SERVER = dict(type='mcp',server_label='project')
OK = ('original','auto','mixed','server','all','space','qualified','custom','web','file','program')
BAD = ('mode','empty','extra','wrong','nested','duplicate','shadow','foreign','policy','global',
       'unloaded','hidden','alias','missing','bad-label','duplicate-server','whole','kind','key','many')


def change(s, route, label):
    src = s['source']
    body, reply = ((src['request'],src['resource']) if route=='parent' else (s['body'],s['reply']))
    initial = body['tool_choice']
    choices = [READ,MCP] if route=='parent' else [MCP]
    group = dict(type='allowed_tools',mode='auto',tools=choices)
    other = dict(type='function',name='other')
    declared = dict(other,strict=True,parameters=dict(type='object',properties={},required=[],additionalProperties=False))
    branch = dict(type='namespace',name='docs',description='Docs',tools=[declared])
    qualified = dict(other,name='docs.other')
    if label in ('original','auto','mode','empty','extra','wrong','nested','mixed','all','server','many'):
        pick = dict(original=initial,auto='auto',mode='sometimes',mixed=group,all=dict(group,mode='required'),
                    server=dict(group,tools=[*choices[:-1],dict(SERVER,name=None)]),
                    empty=dict(group,tools=[]),extra=dict(group,additional=True),wrong=dict(group,mode='sometimes'),
                    nested=dict(group,tools=[*choices,dict(group,tools=[READ])]),many=dict(group,tools=[MCP]*129))[label]
    else:
        def extend(*tools):
            body['tools'].extend(deepcopy(tools))
            reply['tools'].extend(deepcopy(tools))
        if label in ('space','qualified','alias','shadow','hidden','global'):
            extend(branch)
        if label=='shadow':
            extend(dict(branch,name='archive'))
        if label in ('hidden','program'):
            extend(dict(type='programmatic_tool_calling'))
            if label=='hidden':
                extend(dict(declared,allowed_callers=['programmatic']))
        if label=='unloaded':
            extend(dict(declared,defer_loading=True),dict(type='tool_search',execution='server'))
        if label=='custom':
            extend(dict(type='custom',name='other'))
        if label=='file':
            extend(dict(type='file_search',vector_store_ids=['vs_docs']))
        if label=='web':
            extend(dict(type='web_search'))
        extra = {'space':[other],'qualified':[qualified],'alias':[other,qualified],'shadow':[other],
                 'global':[dict(other,name='unknown')],'hidden':[other],'unloaded':[other],
                 'foreign':[dict(MCP,server_label='other')],'policy':[dict(MCP,name='write')],
                 'bad-label':[dict(MCP,server_label='')],'duplicate-server':[dict(MCP)],
                 'whole':[SERVER],'kind':[dict(type='custom',name=READ['name'])],
                 'key':[dict(MCP,extra=None)],'missing':[dict(type='file_search')],
                 'duplicate':[choices[0]],'custom':[dict(type='custom',name='other')],
                 'file':[dict(type='file_search')],'web':[dict(type='web_search_2025_08_26')],
                 'program':[dict(type='programmatic_tool_calling')]}[label]
        pick = dict(group,tools=[*choices,*extra])
    body['tool_choice']=deepcopy(pick)
    reply['tool_choice']=deepcopy(pick)


def cases():
    seed = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get','key','ok'):
        base = plain(deepcopy(seed[mode+'/title/explicit']))
        for route in ('parent','child'):
            if mode=='ok' and route=='child':
                continue
            for label in (*OK,*BAD):
                if label=='all' and route=='child':
                    continue
                sample = deepcopy(base)
                if mode=='ok' and label in BAD:
                    sample['issued'] = deepcopy(sample['source'])
                change(sample,route,label)
                sample['outcome'] = 'invalid' if label in BAD else 'ok'
                samples[f'{mode}/{route}/{label}'] = sample
    return samples
