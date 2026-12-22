"""Split the registered parent at either side of the child. Keep the stored pages fixed."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-prompt-agent-20261223'


def cases(*, extended=True):
    previous = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get', 'key', 'ok'):
        for split in ('call', 'child', 'reference'):
            rules = ['success', 'page', 'child-page', 'result-page']
            if mode != 'ok':
                rules += ['missing', 'wrong-id', 'wrong-action', 'collision', 'duplicate', 'foreign', 'steering']
                if split == 'reference':
                    rules += ['missing-original', 'reused', 'unused']
            for rule in rules:
                base_rule = rule if rule.endswith('page') else 'success'
                s = deepcopy(previous[mode+'/parent/'+base_rule])
                src = s['source']
                template = s['pv']['definition']['request']['input']
                user, call, child, result = template
                assert isinstance(src['request']['input'], str)
                query = dict(role='user', content=src['request']['input'])
                if rule == 'wrong-id':
                    result['call_id'] = 'other'
                if rule == 'wrong-action':
                    result['action'] = 'send_message'
                if rule == 'collision':
                    result['id'] = child['id']
                if rule == 'foreign':
                    child['agent']['agent_name'] = 'root/other'
                if split == 'reference':
                    saved = deepcopy(s['before']['items'][1:4])
                    for record, item in zip(saved, (call, child, result)):
                        record.update({k:v for k,v in item.items() if k not in ('id','content')})
                    if rule == 'collision':
                        saved[2]['id'] = saved[1]['id']
                    call, child, result = [dict(type='item_reference', id=r['id']) for r in saved]
                    if rule == 'missing-original':
                        saved.pop()
                    if rule == 'unused':
                        saved.append(dict(saved[0], id='extra'))
                    src['history'] = dict(referenced_items=saved)
                template[:] = [user, call]
                tail = []
                if split == 'child':
                    template.append(child)
                else:
                    tail.append(child)
                if rule == 'steering':
                    tail.append(dict(role='developer', content='unexpected'))
                if rule != 'missing':
                    tail.append(result)
                if rule == 'duplicate':
                    tail.append(call)
                if rule == 'reused':
                    tail.append(result)
                src['request']['input'] = tail + [query]
                s['outcome'] = 'ok' if rule == 'success' else 'invalid'
                samples[mode+'/'+split+'/'+rule] = s
    # The old reader fails while *creating* the split cursor. Compare GET
    # and replay-only POST directly, and require resume from the new reader.
    if not extended:
        return {k:v for k,v in samples.items() if not k.startswith('ok/') and k.endswith('/success')}
    return samples
