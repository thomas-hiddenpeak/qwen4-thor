"""Project-title lookup. The parent discovers its client tool across a prompt boundary."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'


def cases(*, extended=True):
    previous = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get', 'key', 'ok'):
        for split in ('client', 'server', 'reference'):
            rules = ['success', 'query-page', 'result-page']
            if mode != 'ok':
                rules += ['missing', 'wrong-id', 'mode', 'null', 'literal', 'duplicate', 'steering',
                          'progress', 'incomplete', 'absent', 'wrong-prior']
                if split == 'reference':
                    rules += ['missing-original', 'reused', 'unused']
            for rule in rules:
                s = deepcopy(previous[mode+'/title/history'])
                src = s['source']
                request = src['request']
                user = dict(role='user', content=request['input'])
                template = s['pv']['definition']['request']['input']
                # The only retained source of the parent function is its search result.
                tool = request['tools'].pop()
                assert src['resource']['tools'].pop() == tool and tool['name'] == 'read_release_number'
                server = split == 'server'
                binding = dict(execution='server' if server else 'client', status='completed',
                               call_id=None if server else 'lookup_release')
                before = s['before']['items']
                call = dict(type='tool_search_call', id=before[1]['id'], arguments={'query':'release'}, **binding)
                result = dict(type='tool_search_output', id=before[2]['id'], tools=[tool], **binding)
                if rule == 'wrong-id':
                    result['call_id'] = 'other'
                if rule == 'mode':
                    result['execution'] = 'client' if server else 'server'
                if rule == 'null':
                    result['execution'] = None
                if rule in ('progress','incomplete'):
                    result['status'] = 'in_progress' if rule == 'progress' else 'incomplete'
                if rule == 'absent':
                    result['tools'] = []
                before[1:3] = deepcopy([call, result])
                data = [row for page in s['pages'] for row in page['data']]
                for k, row in enumerate((call,result), 1):
                    assert data[k]['id'] == row['id']
                    data[k].clear()
                    data[k].update(deepcopy(row))
                originals = [call]
                template[1:] = [dict(type='item_reference', id=call['id'])]
                if rule == 'literal':
                    template[1:] = [call]
                    originals.clear()
                if split == 'reference':
                    originals.append(result)
                    tail = [dict(id=result['id'])]
                else:
                    item = {k:v for k,v in result.items() if k != 'id'}
                    if not server and rule not in ('null','mode'):
                        del item['execution']
                    if rule == 'success':
                        item['status'] = None
                    tail = [item]
                if rule == 'steering':
                    tail.insert(0,dict(role='developer',content='unexpected'))
                if rule == 'missing':
                    tail.clear()
                if rule in ('duplicate', 'reused'):
                    tail.append(deepcopy(result if rule=='duplicate' else tail[0]))
                if rule == 'missing-original':
                    originals.pop()
                if rule == 'unused':
                    originals.append(dict(result,id='unused'))
                if rule == 'wrong-prior':
                    before[1]['arguments']['query'] = 'other'
                if rule == 'query-page':
                    data[1]['arguments']['query'] = 'other'
                    s['failure_at'] = 2
                if rule == 'result-page':
                    data[2]['tools'][0]['name'] = 'other'
                    s['failure_at'] = 3
                request['input'] = tail + [user]
                src['history'] = dict(referenced_items=originals)
                s['outcome'] = 'ok' if rule == 'success' else 'invalid'
                samples[mode+'/'+split+'/'+rule] = s
    if not extended:
        return {k:v for k,v in samples.items() if not k.startswith('ok/') and k.endswith('/success')}
    return samples
