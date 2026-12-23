"""Multi-agent selector and request binding for read-only project recovery."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'
VALID = dict(empty=None, off=dict(enabled=False), on=dict(enabled=True),
             zero=dict(enabled=True, max_concurrent_subagents=0),
             explicit=dict(enabled=False, max_concurrent_subagents=1.0))
BAD = dict(missing={}, switch=dict(enabled=1), extra=dict(enabled=True, count=2),
           negative=dict(enabled=False, max_concurrent_subagents=-1),
           fraction=dict(enabled=True,max_concurrent_subagents=0.5),
           boolean=dict(enabled=True,max_concurrent_subagents=True),
           none=dict(enabled=False,max_concurrent_subagents=None))


def cases():
    seed = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get','key','ok'):
        labels = {'omitted':None, **VALID, **({} if mode=='ok' else BAD)}
        for route in ('parent','child','both'):
            for label, value in labels.items():
                if route == 'both' and label not in ('on','empty'):
                    continue
                if label == 'omitted' and route != 'parent':
                    continue
                sample = deepcopy(seed[mode+'/title/history'])
                if label != 'omitted':
                    if route != 'child':
                        sample['source']['request']['multi_agent'] = deepcopy(value)
                    if route != 'parent':
                        sample['body']['multi_agent'] = deepcopy(value)
                sample['outcome'] = 'invalid' if label in BAD else 'ok'
                samples[f'{mode}/{route}/{label}'] = sample
    return samples

def echoes():
    seed = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    value = dict(enabled=True, max_concurrent_subagents=1)
    for mode in ('get','key','ok'):
        for label, returned in [('same', value), ('different', dict(value, enabled=False)), ('null', None),
                                ('slots',dict(value, max_concurrent_subagents=2)), ('extra',dict(value,count=1)),
                                ('literal',{'model_extra':{'multi_agent':dict(enabled=False)}})]:
            sample = deepcopy(seed[mode+'/title/history'])
            sample['body']['multi_agent'] = deepcopy(value)
            fields = returned if label == 'literal' else dict(multi_agent=returned)
            if mode == 'ok':
                import json
                blocks = sample['reply'].split('\r\n\r\n')
                for i,block in enumerate(blocks):
                    if 'data: ' not in block:
                        continue
                    head,text = block.split('data: ',1)
                    event = json.loads(text)
                    if 'response' in event:
                        event['response'].update(fields)
                        blocks[i] = head+'data: '+json.dumps(event,ensure_ascii=False,separators=(',',':'))
                sample['reply'] = '\r\n\r\n'.join(blocks)
            else:
                sample['reply'].update(fields)
            samples[f'{mode}/echo/{label}'] = sample
    return samples
