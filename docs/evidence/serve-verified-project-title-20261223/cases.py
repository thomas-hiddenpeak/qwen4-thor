"""Retain the approved MODEL.md snapshot independently of the registered format."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / 'serve-followup-prompt-20261223'


def cases(*, extended=True):
    prior = runpy.run_path(str(BASE/'cases.py'))['cases']()
    rows = {}
    for mode in ('get','key','ok'):
        basic = ('explicit','inherit','other-format','outside','override','refusal','snapshot',
                     'override-plain','null','null-format','wrong-default','page')
        extra = ('reference','history','wrong-history','false-review','foreign-approval','missing-bindings',
                 'changed-version','wrong-title','wrong-parent-format','null-registered','bad-schema',
                 'wrong-reference','wrong-version','other-type','late-loss','bad-output')
        for rule in basic+(extra if extended else ()):
            if mode=='ok' and rule in ('null','null-format','refusal','null-registered','bad-schema','wrong-parent-format'):
                continue
            s = deepcopy(prior['doc/'+mode+'/correct'])
            version = s['fv']['definition']['request']
            # The prior captured function is synchronous. Keep a steering
            # user message, not a developer update while awaiting its result.
            version['input'][0]['role'] = 'user'
            data = [entry for p in s['pages'] for entry in p['data']]
            data[len(s['before']['items'])]['role'] = 'user'
            settings = s['body']['text']
            version['text'] = deepcopy(settings)
            if rule in ('explicit','override'):
                if rule=='override':
                    version['text'] = {'format':{'type':'text'},'verbosity':'high'}
            elif rule=='override-plain':
                s['body']['text'] = {'verbosity':'medium'}
            elif rule=='null':
                s['body']['text'] = None
            elif rule=='null-format':
                s['body']['text'] = dict(format=None)
            else:
                del s['body']['text']
            if rule=='wrong-parent-format':
                s['pv']['definition']['request']['text'] = deepcopy(settings)
            if rule=='null-registered':
                version['text'] = None
            if rule=='bad-schema':
                version['text']['format']['strict'] = 'false'
            if rule in ('reference','wrong-reference','history','wrong-history'):
                slot = len(s['before']['items'])
                item = data[slot]
                version['input'] = [dict(id=item['id'])]
                s['fv']['definition']['variables'] = {}
                del s['body']['prompt']['variables']
                s['promptItems'] = [deepcopy(item)]
                if rule=='wrong-reference':
                    s['promptItems'][0]['content'][0]['text'] = 'other'
            if rule in ('history','wrong-history'):
                call = dict(type='function_call',name='old',arguments='{}',call_id='earlier')
                result = dict(type='function_call_output',id='item_old_answer',output='old',call_id=None)
                pr = s['pv']['definition']['request']
                pr['input'] = [dict(role='user',content=pr['input']), call, result]
                saved = dict(result,call_id='earlier',status='completed')
                s['source']['history'] = dict(referenced_items=[deepcopy(saved)])
                pair = [dict(call,id='item_old_call',status='completed'),saved]
                s['before']['items'][1:1] = deepcopy(pair)
                data[1:1] = deepcopy(pair)
                step = s['limit']
                s['pages'] = []
                for i in range(0,len(data),step):
                    page = data[i:i+step]
                    s['pages'].append(dict(object='list',data=page,first_id=page[0]['id'],
                                           last_id=page[-1]['id'],has_more=i+step<len(data)))
                s['budget'] = len(s['pages'])
                s['calls'] = 1+s['budget']
                if rule=='wrong-history':
                    data[2]['output'] = 'replacement'
            if rule=='page':
                s['pages'][-1]['data'][-1]['output'] = '795'
            if rule=='snapshot':
                records = BASE.parent / 'serve-followup-structured-20261222' / 'records.json'
                s['record'] = json.loads(records.read_bytes())['older']['record']
            if mode=='ok':
                events = [json.loads(chunk.split('data: ',1)[1]) for chunk in s['reply'].split('\r\n\r\n') if chunk]
                snapshots = [e['response'] for e in events if 'response' in e]
            else:
                snapshots = [s['reply']]
            if rule in ('reference','history','wrong-history','wrong-reference'):
                for r in [*snapshots,*(e['response'] for e in s.get('prefix',[]) if 'response' in e)]:
                    del r['prompt']['variables']
            for reply in snapshots:
                if rule=='wrong-version':
                    reply['prompt']['version'] = '9'
                if rule=='other-type':
                    reply['text']['format'] = dict(type='json_object')
                if rule in ('wrong-title','bad-output') and reply['output']:
                    part = reply['output'][-1]['content'][0]
                    answer = dict(s['expected'],title='Other' if rule=='wrong-title' else 794)
                    original = part['text']
                    part['text'] = json.dumps(answer)
                    if mode=='ok':
                        for event in events:
                            if event.get('delta')==original:
                                event['delta'] = part['text']
                            if event.get('text')==original:
                                event['text'] = part['text']
                            for item in (event.get('part'),(event.get('item',{}).get('content') or [None])[0]):
                                if item and item.get('text')==original:
                                    item['text'] = part['text']
                if rule=='other-format':
                    reply['text']['format']['name'] = 'different'
                if rule=='wrong-default':
                    reply['text']['verbosity'] = 'high'
                if rule=='refusal':
                    reply['output'][-1]['content'] = [dict(type='refusal', refusal='Denied.')]
                if rule=='override-plain':
                    reply['text']['format'] = dict(type='text')
            if mode=='ok' and rule=='override-plain':
                for event in s['prefix']:
                    if 'response' in event:
                        event['response']['text']['format'] = dict(type='text')
            if rule=='outside':
                # A valid JSON object which no longer satisfies the retained schema.
                for r in [*snapshots,*(e['response'] for e in s.get('prefix',[]) if 'response' in e)]:
                    r['text']['format']['schema']['properties']['title']['maxLength'] = 1
                version['text']['format']['schema']['properties']['title']['maxLength'] = 1
            if mode=='ok':
                s['reply'] = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e,ensure_ascii=False)+'\r\n\r\n' for e in events)
            if rule in ('missing-bindings','changed-version','foreign-approval','false-review','late-loss'):
                s['alter'] = rule
            s['outcome'] = ('ok' if rule in ('explicit','inherit','override','reference','history') else 'refusal'
                            if rule=='refusal' else 'invalid')
            rows[mode+'/title/'+rule] = s
    return rows
