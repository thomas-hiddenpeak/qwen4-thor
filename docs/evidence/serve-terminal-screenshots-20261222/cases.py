"""Mix real stored screenshot projections into synthetic Responses receipts."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PREVIOUS = runpy.run_path(str(HERE.parent/'serve-client-action-receipts-20261221/cases.py'))
SELECT = 'computer_call_output.output.image_url'


def scenarios():
    with gzip.open(HERE.parent/'serve-native-computer-20261221/thor.json.gz') as f:
        pages = {r['name']:r['response']['data'][-1] for r in json.load(f)['requests']
                 if r['name'] in ('modern-page','modern-selected','preview-page','preview-selected')}
    hidden, url, file = [pages[key] for key in ('modern-page','modern-selected','preview-page')]
    assert file == pages['preview-selected']
    shot = hidden['output']
    assert shot == {'type':'computer_screenshot'} and 'image_url' in url['output']
    assert dict(url,output=shot) == hidden and 'file_id' in file['output']
    damaged = dict(url,output=dict(shot,image_url='AB=='))
    # name, original or resolved history, receipt, request selector, reference, old and new acceptance
    for row in [
        ('reveal', hidden, url, True, True, True, True),
        ('opaque', None, url, True, True, True, True),
        ('private', url, hidden, False, False, True, True),
        ('file', file, file, True, False, True, True),
        ('kept', file, file, False, True, True, True),
        ('missing', hidden, hidden, True, True, True, False),
        ('broken', hidden, damaged, True, True, True, False),
        ('authority', None, dict(url,output=dict(shot,image_url='https://u@host/')), True, True, True, False),
        ('dual', None, dict(url,output=dict(file['output'],image_url='AQ==')), True, True, True, False),
        ('file-id', None, dict(file,output=dict(shot,file_id='x/y')), False, True, True, False),
        ('bad-original', damaged, hidden, False, False, True, False),
        ('redacted-original', hidden, hidden, False, False, True, False),
        ('changed', file, dict(file,output=dict(shot,file_id='other')), True, True, False, False),
        ('leak', url, url, False, False, False, False),
        ('foreign', file, dict(file,call_id='foreign'), False, False, False, False),
        ('wrong-item', file, dict(file,id='other'), False, True, False, False),
        ('checks', file, dict(file,acknowledged_safety_checks=[dict(id='new')]), False, False, False, False),
    ]:
        yield (*row, [])
    a = dict(id='A',code='inspect',message='Check target')
    b = dict(id='B')
    for label, pending, accepted, ok in [
        ('reordered',[a,b],[b,a],True),
        ('minimal',[a,b],[dict(id='A',code=None),b],True),
        ('no-list',None,[a],True),
        ('missing',[a],None,False),
        ('foreign',[a],[b],False),
        ('duplicate',[a],[a,a],False),
        ('unknown',[],[a],False),
        ('code',[a],[dict(a,code='other')],False),
        ('message',[a],[dict(a,message='changed')],False),
        ('invented',[b],[dict(b,code='inspect')],False),
        ('reused',[a,a],[a],False),
    ]:
        result = dict(file)
        if accepted is not None:
            result['acknowledged_safety_checks'] = accepted
        yield 'safety-'+label,None,result,False,True,True,ok,pending


def cases():
    data = {}
    seeds = PREVIOUS['cases']()
    answers = PREVIOUS['BASE']['cases']()
    for key, seed in seeds.items():
        if not key.startswith('computer-hidden/'):
            continue
        suffix, mode = key.split('/')[-1], seed['mode']
        keyed = mode.startswith('key-')
        for status in ('completed','failed','incomplete','cancelled','answer','conflict'):
            if status in ('cancelled','answer','conflict') and mode not in ('get','key-json'):
                continue
            for label, prior, item, selected, ref, old, new, pending in scenarios():
                row = deepcopy(seed)
                saved = json.loads(row['saved'])
                target = json.dumps(saved['output'][1])
                call = dict(row['body']['input'][0],call_id=item['call_id'])
                if pending is None:
                    del call['pending_safety_checks']
                else:
                    call['pending_safety_checks'] = pending
                if prior:
                    call['call_id'] = prior['call_id']
                source = dict(type='item_reference',id=(prior or item)['id']) if ref else prior
                row['body']['input'] = [call,source]
                if ref and prior:
                    row['history'] = dict(referenced_items=[prior])
                row['include'] = [SELECT] if selected else []
                # A GET chooses independently of creation. A keyed replay
                # instead retains exactly the original creation projection.
                if selected == keyed:
                    row['body']['include'] = [SELECT]
                wire = row['wire'].replace(target,json.dumps(item))
                if status in ('answer','conflict'):
                    saved = json.loads(answers['function/answer/'+suffix]['saved'])
                    saved['output'].append(item)
                    if status == 'answer':
                        del saved['output'][0]  # No pending action alongside a final answer.
                        state = 'answer'
                    else:
                        old = new = False
                        state = 'both'
                else:
                    saved['output'][1] = item
                    state = 'tool' if status=='completed' else status
                    if status != 'completed':
                        old = True
                        before = json.dumps(saved)
                        saved['status'] = status
                        if status == 'failed':
                            saved['error'] = dict(code='server_error',message='stopped')
                        if status == 'incomplete':
                            saved['incomplete_details'] = dict(reason='max_output_tokens')
                        if mode not in ('get','key-json','lookup'):
                            assert before in wire
                            wire = wire.replace(before,json.dumps(saved)).replace('response.completed','response.'+status)
                data[status+'/'+label+'/'+suffix] = dict(row,saved=json.dumps(saved),wire=wire,
                    baseline=state if old else 'rejected',target=state if new else 'rejected')
    return data
