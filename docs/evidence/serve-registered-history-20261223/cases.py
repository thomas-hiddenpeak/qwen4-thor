"""Read one approved project title while varying literal registered history."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parent.parent / 'serve-verified-project-title-20261223'


def captured():
    data = (BASE.parent/'serve-compaction-business-20261109'/'automatic.wire').read_bytes()
    frames = [json.loads(r[5:]) for r in data.splitlines() if r.startswith(b'data: {')]
    compact, reasoning = frames[-1]['response']['output'][:2]
    assert compact['type']=='compaction' and reasoning['type']=='reasoning'
    return compact, reasoning


def cases(*, extended=True):
    old = runpy.run_path(str(BASE/'cases.py'))['cases']()
    saved_compaction, saved_reasoning = captured()
    rows = {}
    legal = ('parent','later','parent-call','parent-ref','later-ref','compact','compact-id','reasoning-record','leading','leading-ref','compact-ref')
    page = ('altered','altered-compact','altered-ref','altered-parent')
    invalid = ('duplicate','missing-summary','wrong-part','missing-ref','foreign-ref','bad-id','bad-compact',
               'changed-parent','extra-tool')
    if extended:
        legal += ('mixed',)
        page += ('altered-mixed',)
        invalid += ('unknown','steered','steered-ref','steered-record')
    for mode in ('get','key','ok'):
        for rule in legal+page+invalid:
            if not extended and (mode=='ok' or rule in page+invalid or rule in ('leading','leading-ref','compact-ref')):
                continue
            if mode=='ok' and rule in invalid:
                continue
            s = deepcopy(old[mode+'/title/'+('history' if rule=='parent-call' else 'inherit')])
            data = [deepcopy(item) for p in s['pages'] for item in p['data']]
            template = s['fv']['definition']['request']
            index = len(s['before']['items'])+1
            item = dict(type='reasoning',id='rs_previous',summary=[dict(type='summary_text',text='{{literal}}')],
                        content=[dict(type='reasoning_text',text='retained')])
            if rule in ('compact','compact-id','compact-ref','leading','leading-ref','bad-id','bad-compact','altered-compact'):
                item = deepcopy(saved_compaction)
            if rule in ('reasoning-record','steered-record'):
                item = deepcopy(saved_reasoning)
            if rule=='duplicate':
                item['id'] = data[0]['id']
            if rule=='missing-summary':
                del item['summary']
            if rule=='wrong-part':
                item['content'][0]['type'] = 'input_text'
            if rule=='extra-tool':
                item['tools'] = []
            if rule=='bad-id':
                item['id'] = 'cmp_other'
            if rule=='bad-compact':
                item['encrypted_content'] = ''
            saved = deepcopy(item)
            if item['type']=='reasoning' and 'encrypted_content' in item:
                saved['encrypted_content'] = None
            if rule=='compact-id':
                del item['id']
            if rule in ('parent','parent-call','parent-ref','changed-parent','altered-parent'):
                template = s['pv']['definition']['request']
                if isinstance(template['input'],str):
                    template['input'] = [dict(role='user',content=template['input'])]
                index = 1
                s['before']['items'][index:index] = [deepcopy(saved)]
                if rule=='changed-parent':
                    s['before']['items'][index]['summary'][0]['text'] = 'changed'
            if rule.endswith('-ref'):
                if rule=='parent-ref':
                    s['source']['history'] = dict(referenced_items=[deepcopy(saved)])
                elif rule!='missing-ref':
                    s['promptItems'] = [deepcopy(saved)]
                    if rule=='foreign-ref':
                        s['promptItems'][0]['id'] = 'rs_other'
                item = dict(type='item_reference',id=item['id'])
            if rule in ('leading','leading-ref') or (extended and index > 1 and saved['type']=='reasoning'
                                                     and not rule.startswith('steered')):
                index -= 1
                template['input'].insert(0,item)
            else:
                template['input'].insert(1,item)
            if rule in ('mixed','altered-mixed','unknown'):
                hosted = [dict(type='file_search_call',id='fs_old',status='completed',queries=['q'],results=[]),
                          dict(type='web_search_call',id='ws_old',status='failed'),
                          dict(type='code_interpreter_call',id='ci_old',status='completed',container_id='c',
                               code='{{literal}}',outputs=[])]
                if rule=='unknown':
                    hosted[1]['type'] = 'unknown'
                template['input'][1:1] = deepcopy(hosted)
                hosted[0]['results'] = hosted[2]['outputs'] = None
                if rule=='altered-mixed':
                    hosted[0]['queries'] = ['another']
                data[index:index] = hosted
            if rule in page and rule!='altered-mixed':
                if rule=='altered-compact':
                    saved['encrypted_content'] += 'x'
                else:
                    saved['content'][0]['text'] = 'different'
            s['failure_at'] = 2 + (index + int(rule=='altered-mixed'))//s['limit']
            data.insert(index,saved)
            step = s['limit']
            s['pages'] = []
            for i in range(0,len(data),step):
                block = data[i:i+step]
                s['pages'].append(dict(object='list',data=block,first_id=block[0]['id'],
                                       last_id=block[-1]['id'],has_more=i+step<len(data)))
            s['budget'] = len(s['pages'])
            s['calls'] = 1 + s['budget']
            s['outcome'] = 'ok' if rule in legal else 'invalid'
            rows[mode+'/history/'+rule] = s
    return rows
