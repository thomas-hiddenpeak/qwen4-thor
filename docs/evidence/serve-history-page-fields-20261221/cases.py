"""Page-level controls, historical data and explicit projections."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
SINGLE = HERE.parent/'serve-conversation-item-read-20261221'
VIEWS = HERE.parent/'serve-history-selectors-20261221'
MEDIA = HERE.parent/'serve-history-media-pages-20261221'


def records():
    native = json.loads((HERE/'native.json').read_bytes())
    pending = native.copy()
    def read(key, task):
        record = pending.pop(key)
        assert record['task'] == task
        return record['reply']
    runpy.run_path(str(HERE/'native.py'))['exercise'](read)
    assert not pending
    return {k:r['reply']['value'] for k,r in native.items() if r['reply']['status'] == 200}


def page(*items):
    return dict(object='list', first_id=items[0]['id'], last_id=items[-1]['id'],
                data=list(items), has_more=False)


def cases(conversation):
    first = dict(id='cursor', type='message', status='completed', role='user',
                 content=[dict(type='input_text', text='first')])
    prefix = dict(id='first', type='compaction', encrypted_content='retained')
    old, _ = runpy.run_path(str(SINGLE/'cases.py'))['cases']()
    samples = {r['name'][7:]:json.loads(r['raw']) for r in old if r['name'].startswith('stored-')}
    assert len(samples) == 29
    native = records()
    result = []
    for beta in ((False,) if conversation else (False,True)):
        def add(name, obj, ok=True, multi=False, save=False):
            result.append(dict(id='conv_fields' if conversation else 'resp_fields',
                               name=('beta/' if beta else '')+name, code=200, raw=json.dumps(obj),
                               query=dict(limit=10, order='asc', include=[]), beta=beta, multi=multi,
                               save=save, start=save, after=not save, ok=ok))

        add('first', dict(page(first), has_more=True), save=True)
        add('extra-key', dict(page(prefix), next_id='other'), False)
        add('unknown', page(prefix, dict(id='next', type='constructor')), False)
        add('missing-status', page(prefix, dict(id='next', type='function_call_output', output='ok')), False)
        add('legacy-body', page(dict(first, id='next', content='old')), False)
        add('shell', page(dict(samples['local_shell_call_output'], call_id='')), False)
        add('approval', page(dict(samples['mcp_approval_response'], request_id='different')), False)
        add('legacy-phase', page(dict(first, id='u', phase='commentary')), conversation)
        for kind, value in samples.items():
            if kind in ('custom_tool_call','custom_tool_call_output'):
                status = dict(value, status='completed')
                add('other-'+kind, page(prefix, status if conversation else value), False)
                if not conversation:
                    value = status
            add('public-'+kind, page(prefix, value))
            add('extra-'+kind, page(prefix, dict(value, q4t_unknown=0)), False)
        for name, obj in native.items():
            add('read-'+name, obj, not conversation or name != 'custom-inputs')
        agent = dict(id='agent', type='multi_agent_call', action='list_agents', arguments='{}', call_id='c')
        reply = dict(id='result', type='multi_agent_call_output', action='list_agents', call_id='c',
                     output=[dict(type='output_text', text='ok')])
        message = dict(id='msg', type='message', role='assistant', status='completed',
                       agent=dict(agent_name='worker'),
                       content=[dict(type='output_text', text='ok', annotations=[], logprobs=[])])
        for item in (agent,reply,message):
            key = item['type']
            add('unselected-'+key, page(prefix, item), False)
            if not conversation:
                add('selected-'+key, page(prefix, item), multi=True)
                bad = dict(item, **({'role':'user'} if item is message else {'action':'bad'}))
                add('invalid-'+key, page(prefix, bad), False, multi=True)
        if not conversation:
            for name, obj in native.items():
                add('agents-'+name, obj, multi=True)
        add('explicit-recheck', page(prefix, samples['function_call_output']))
    assert len({r['name'] for r in result}) == len(result)
    return result


def regression(source, conversation):
    # Retain the original captures verbatim as negative controls. Enrich only
    # the shortened positive fixtures, so the cursor and projection tests
    # continue reaching their original assertions.
    cases = runpy.run_path(str(source/'cases.py'))['cases'](conversation)
    extra = []
    for row in cases:
        key = row['name'].split('/')[-1]
        if key == 'commit' and (source == VIEWS or conversation):
            replacement = dict(role='user', status='completed', type='message', id='cursor',
                               content=[dict(type='input_text', text='old')])
        elif key == 'opaque':
            replacement = dict(json.loads(row['raw'])['data'][-1], status='completed', call_id='c')
        elif key == 'unrelated':
            replacement = dict(type='tool_search_call', id='search', status='completed',
                               execution='client', call_id='c', arguments=[dict(type='input_file')])
        else:
            continue
        orig = deepcopy(row)
        orig.update(name='short/'+row['name'], ok=False, save=False)
        extra.append(orig)
        obj = json.loads(row['raw'])
        obj['data'][-1] = replacement
        obj.update(first_id=obj['data'][0]['id'], last_id=replacement['id'])
        row.update(raw=json.dumps(obj), adapted=True)
    return cases+extra
