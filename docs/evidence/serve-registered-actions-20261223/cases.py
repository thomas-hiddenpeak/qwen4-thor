"""Exercise historical client results without dispatching any of the actions."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parent.parent / 'serve-verified-project-title-20261223'


def examples():
    # Offline examples only. No commands or operations are evaluated.
    folder = BASE.parent
    history = json.loads((folder/'serve-shell-history-20261126'/'history.json').read_bytes())
    shell = history['request']['input']
    assert [t['type'] for t in shell] == ['shell_call','shell_call_output']
    computer = (folder/'serve-native-computer-20261221'/'inputs.jsonl').read_bytes().splitlines()
    screen = json.loads(computer[3])['input']
    assert [t['type'] for t in screen] == ['computer_call','computer_call_output']
    local = json.loads((folder/'serve-local-shell-20261126'/'business.json').read_bytes())['client']
    native = json.loads(gzip.decompress((folder/'serve-conversation-public-shapes-20261218'/'native.json.gz').read_bytes()))
    saved = {r['label']:r for r in native['native']}
    patch = []
    for index in (14,15):
        prefix = 'conversation_item_' + str(index) + '_valid/'
        original, write, replay = (saved[prefix+k] for k in ('item','original','replay'))
        assert original['reply'] == write['reply'] == replay['reply']
        row, = original['reply']['data']
        patch.append(dict(row, status='completed'))
    assert patch[0]['call_id'] == patch[1]['call_id']
    return dict(shell=shell, screen=screen, patch=patch, local=[
        dict(type='local_shell_call',id=local['item'],call_id=local['call_id'],status='completed',
             action=dict(type='exec',command=['read_project_title'],env={})),
        dict(type='local_shell_call_output',id=local['call_id'],output=local['answer'])])


def projected(rows):
    call, result = deepcopy(rows)
    call.setdefault('id','call_record')
    result.setdefault('id','result_record')
    if result['type']=='computer_call_output':
        result['status'] = 'completed'
    elif result['type']=='local_shell_call_output':
        result['call_id'] = result['id']
    return [call,result]


def cases(*, extended=True):
    prior = runpy.run_path(str(BASE/'cases.py'))['cases']()
    scenarios = {}
    for mode in ('get','key','ok'):
        for family, pair in examples().items():
            for change in ('parent','follow','reference','page','changed','orphan','mismatch','duplicate','wrong-id'):
                if not extended and (mode=='ok' or change not in ('parent','follow','reference')):
                    continue
                if change in ('orphan','mismatch','duplicate','wrong-id') and mode=='ok':
                    continue
                s = deepcopy(prior[mode+'/title/inherit'])
                data = [deepcopy(t) for page in s['pages'] for t in page['data']]
                saved = projected(pair)
                items = deepcopy(pair)
                index = len(s['before']['items'])
                template = s['fv']['definition']['request']
                start = 0
                if change=='parent':
                    template = s['pv']['definition']['request']
                    if isinstance(template['input'],str):
                        template['input'] = [dict(role='user',content=template['input'])]
                    start = index = 1
                    s['before']['items'][index:index] = deepcopy(saved)
                elif change=='reference':
                    s['promptItems'] = deepcopy(saved)
                    items = [dict(type='item_reference',id=t['id']) for t in saved]
                elif change=='wrong-id':
                    items[1]['id'] = saved[0]['id']
                    items[0]['id'] = saved[0]['id']
                elif change=='changed':
                    if family=='patch':
                        saved[1]['output'] = 'altered'
                    elif family=='screen':
                        saved[1]['output']['file_id'] = 'other'
                    elif family=='shell':
                        saved[1]['output'][0]['stdout'] = 'changed'
                    else:
                        saved[1]['output'] = 'altered'
                elif change=='orphan':
                    items.reverse()
                elif change=='mismatch':
                    items[1]['call_id'] = 'different'
                elif change=='duplicate':
                    items.append(deepcopy(items[1]))
                elif change=='page':
                    saved[1]['call_id'] = 'different'
                template['input'][start:start] = items
                data[index:index] = saved
                step = s['limit']
                s['failure_at'] = 2 + (index+1)//step
                s['pages'] = []
                for i in range(0,len(data),step):
                    block = data[i:i+step]
                    s['pages'].append(dict(object='list',data=block,first_id=block[0]['id'],
                                           last_id=block[-1]['id'],has_more=i+step<len(data)))
                s['budget'] = len(s['pages'])
                s['calls'] = 1+s['budget']
                s['outcome'] = 'ok' if change in ('parent','follow','reference') else 'invalid'
                scenarios[mode+'/'+family+'/'+change] = s
    if extended:
        scenarios.update(legacy_results(scenarios))
    return scenarios


def legacy_results(prior):
    # A saved result ID can differ from both the original item and its call.
    scenarios = {}
    for mode in ('get','key','ok'):
        for change in ('prior-original','saved-original','missing-original','wrong-target','altered-original',
                       'altered-page','wrong-kind'):
            if mode == 'ok' and change not in ('prior-original','saved-original','altered-page'):
                continue
            parent = change=='prior-original'
            s = deepcopy(prior[mode+'/local/'+('parent' if parent else 'follow')])
            target = s['pv' if parent else 'fv']['definition']['request']['input']
            result = target[2 if parent else 1]
            assert result['type']=='local_shell_call_output' and 'call_id' not in result
            key = result['id']
            result['id'] = 'item_local_original'
            data = [t for page in s['pages'] for t in page['data']]
            index = 2 if parent else len(s['before']['items'])+1
            saved = data[index]
            assert saved['id'] == saved['call_id'] == key
            saved['id'] = result['id']
            for page in s['pages']:
                page.update(first_id=page['data'][0]['id'],last_id=page['data'][-1]['id'])
            original = deepcopy(saved)
            if parent:
                s['before']['items'][index] = deepcopy(saved)
                s['source']['history'] = s['source']['history'] or {}
                s['source']['history'].setdefault('referenced_items',[]).append(original)
            elif change != 'missing-original':
                s['promptItems'] = [original]
            if change=='wrong-target':
                original['call_id'] = 'other'
            elif change=='altered-original':
                original['output'] = 'altered'
            elif change=='wrong-kind':
                original['type'] = 'function_call_output'
                original['status'] = 'completed'
            elif change=='altered-page':
                saved['call_id'] = 'other'
            if change not in ('prior-original','saved-original'):
                s['outcome'] = 'invalid'
            scenarios[mode+'/local/'+change] = s
    for mode in ('get','key','ok'):
        for change in ('skills','bad-skill','nested-author','skills-page'):
            if mode == 'ok' and change not in ('skills','skills-page'):
                continue
            s = deepcopy(prior[mode+'/shell/follow'])
            target = s['fv']['definition']['request']['input']
            data = [t for page in s['pages'] for t in page['data']]
            index = len(s['before']['items'])
            if change == 'nested-author':
                target[1]['output'][0]['created_by'] = 'input'
                data[index+1]['output'][0]['created_by'] = 'input'
            else:
                skill = dict(description='read',name='r',path='/r')
                target[0]['environment']['skills'] = [deepcopy(skill)]
                data[index]['environment']['skills'] = [deepcopy(skill)]
                if change == 'bad-skill':
                    del target[0]['environment']['skills'][0]['name']
                if change=='skills-page':
                    data[index]['environment']['skills'][0]['path'] = '/different'
                    s['failure_at'] = 2+index//s['limit']
            if change!='skills':
                s['outcome'] = 'invalid'
            scenarios[mode+'/shell/'+change] = s
    return scenarios
