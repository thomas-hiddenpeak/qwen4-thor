"""Reuse signed-off action controls, changing the enclosing response status."""
from copy import deepcopy
import json
from pathlib import Path
import re
import runpy

HERE = Path(__file__).resolve().parent
SEEDS = runpy.run_path(str(HERE.parent/'serve-client-action-receipts-20261221/cases.py'))
TAGS = SEEDS['BASE']['BASE']['TAGS']
READER = HERE.parent/'serve-terminal-screenshots-20261222'


def variants():
    for group, source in [('action',SEEDS),('function',SEEDS['PREVIOUS'])]:
        for name, original, result, valid in source['variants']():
            if result['type']!='computer_call_output':
                yield group+'-'+name,original,result,[],[],valid
    # Retain the real approval ID, decision and execution evidence. A
    # synthetic decision echo must not rewrite any of these local facts.
    mcp = runpy.run_path(str(HERE.parent/'serve-mcp-decision-echo-20261221/cases.py'))['cases']()['rows']
    for label in ('approved','denied'):
        for edit in ('match','flip','target','reason','empty','null'):
            sample = mcp[label+'/only/get/'+edit]
            receipt, _, echo = sample['reply']['output']
            body = sample['body']
            yield label+'-'+edit,body['input'],echo,body['tools'],[receipt],edit=='match'
        sample = mcp[label+'/only/get/match']
        execution, _, echo = sample['reply']['output']
        yield label+'-alone',body['input'],echo,body['tools'],[],True
        # Opaque history cannot establish which decision was submitted.
        # However, a visible decision must agree with actual execution.
        opaque = [dict(type='item_reference',id='unknown')]
        for flip in (True,False):
            changed = dict(echo,approve=echo['approve']!=flip)
            yield label+'-opaque-'+str(flip),opaque,changed,body['tools'],[execution],not flip
    for order in ('first','last'):
        for identity in ('same','other'):
            result = dict(type='function_call_output',id='visible',call_id='prior',
                          status='completed',output='record')
            yield 'review-'+identity+'-'+order,opaque,result,[],[],identity!='same'


def cases():
    rows = {}
    source = SEEDS['cases']()
    variants_list = list(variants())
    for name, seed in source.items():
        if not name.startswith('computer-hidden/'):
            continue
        mode = seed['mode']
        for status in ('failed','incomplete','cancelled'):
            if status=='cancelled' and mode not in ('get','key-json'):
                continue
            for label, items, result, tools, extra, valid in variants_list:
                row = deepcopy(seed)
                row['body']['input'] = items
                row['body']['tools'].extend(tools)
                resource = json.loads(row['saved'])
                resource['status'] = status
                if status=='failed':
                    resource['error'] = dict(code='server_error',message='stopped')
                if status=='incomplete':
                    resource['incomplete_details'] = dict(reason='max_output_tokens')
                target = json.dumps(resource['output'][1])
                if label.startswith('review-same-'):
                    result = dict(result,call_id=resource['output'][0]['call_id'])
                resource['output'][1:] = [result,*extra]
                reversed_pair = label.startswith('review-') and label.endswith('-first')
                if reversed_pair:
                    resource['output'].reverse()
                saved,wire = json.dumps(resource),row['wire']
                if mode not in ('get','key-json','lookup'):
                    assert row['saved'] in wire
                    wire = wire.replace(row['saved'],saved).replace('response.completed','response.'+status)
                wire = wire.replace(target,json.dumps(result))
                if reversed_pair:
                    wire = re.sub(r'"output_index": ([01])',lambda m:'"output_index": '+str(1-int(m[1])),wire)
                key = status+'/'+label+'/'+name.split('/')[-1]
                assert key not in rows
                rows[key] = dict(row,wire=wire,saved=saved,include=[],baseline=status,
                                 target=status if valid else 'rejected')
                if label.startswith('review-') and mode in ('get','key-json'):
                    # A JSON lookup need not carry the preceding argument events.
                    # Check both tool types before their invocation is complete.
                    for family in ('function','custom'):
                        clipped = deepcopy(resource)
                        call = clipped['output'][int(reversed_pair)]
                        call.update(status='incomplete',arguments='{')
                        sample = deepcopy(rows[key])
                        if family=='custom':
                            del call['arguments']
                            call.update(type='custom_tool_call',input='par')
                            sample['body']['tools'] = [dict(type='custom',name=call['name'])]
                        sample['saved'] = json.dumps(clipped)
                        rows[key.replace('review-','partial-'+family+'-')] = sample
                    if label.startswith('review-other-'):
                        for scenario, sample in local_aliases(rows[key],reversed_pair):
                            rows[key.replace('review-other-', 'alias-'+scenario+'-')] = sample
    return rows


def local_aliases(seed, reverse):
    call = dict(type='local_shell_call',id='alias',call_id='current',status='completed',
                action=dict(type='exec',command=['read'],env={}))
    prior = dict(type='local_shell_call_output',id='receipt',call_id='prior',output='done')
    for label, item, valid in [
        ('target',dict(prior,call_id='alias'),False),
        ('receipt',dict(prior,id='current'),False),
        ('other',prior,True),
        ('function',dict(prior,type='function_call_output',status='completed',call_id='alias'),True),
    ]:
        sample = deepcopy(seed)
        sample['body']['tools'].append(dict(type='local_shell'))
        saved = json.loads(sample['saved'])
        saved['output'] = [item,call] if reverse else [call,item]
        sample.update(saved=json.dumps(saved),target=saved['status'] if valid else 'rejected')
        yield label,sample
