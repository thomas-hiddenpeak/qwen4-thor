"""Control the visible history independently of the returned action."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent/'serve-structured-dispatch-20261220'
BASE = runpy.run_path(str(PRIOR/'cases.py'))['BASE']


def cases():
    rows = {}

    def add(name, request, events, expected, before='tool', history=None, saved=None, raw=None):
        terminal = events[-1]['response']
        receipt = saved or json.dumps(terminal)
        assert json.loads(receipt)['id'] == terminal['id']
        calls = [item['call_id'] for item in terminal['output']
                 if item['type'] in ('function_call','custom_tool_call')]
        for mode in ['get','stream','numeric','lookup','key-stream'] + ([] if raw else ['key-json']):
            cut = len(events)-2 if mode == 'numeric' else 0
            wire = BASE['wire'](events[:len(events)-1] if mode == 'lookup' else events[cut:], cut)
            if raw and mode in ('stream','key-stream'):
                wire = raw
            body = dict(request, stream=False) if mode == 'key-json' else request
            for beta in (False,True):
                key = name+'/'+mode+('-beta' if beta else '')
                assert key not in rows
                rows[key] = dict(body=body, saved=receipt, wire=wire, mode=mode,
                                 rid=terminal['id'], beta=beta, after=cut-1 if cut else None,
                                 last=len(events)-1, history=history, calls=calls,
                                 expected=expected, before=before)

    previous = runpy.run_path(str(PRIOR/'cases.py'))['cases']()
    for family in ('function','custom'):
        base, original = BASE['tool'](family)
        action = original[-1]['response']['output'][0]
        key = action['call_id']
        prior = dict(action, id='prior')
        result = dict(type=prior['type']+'_output', id='r', call_id=key, output='already read')
        pair = [prior,result]
        different = [dict(row,call_id='older') for row in pair]
        reference = [dict(type='item_reference',id=row['id']) for row in pair]
        marker = dict(type='compaction', id='seal', encrypted_content='sealed')
        inverse = BASE['tool']('custom' if family=='function' else 'function')[1][-1]['response']['output'][0]
        other = [dict(inverse,id='prior'), dict(result,type=inverse['type']+'_output')]
        parent = dict(type='program', caller_id=key)
        mcp = dict(type='mcp_call', id=key, status='completed', name='lookup', arguments='{}',
                   server_label='records', output='done')
        for label, inputs, history in [
                ('pair',pair,None), ('other',other,None), ('fresh',different,None),
                ('gap',[*pair,dict(type='item_reference',id='unresolved')],None),
                ('result',[result],None), ('parent',[dict(result,call_id='child',caller=parent)],None),
                ('mcp',[mcp],None), ('unseen',reference,None),
                ('resolved',reference,dict(referenced_items=pair)),
                ('resolved-fresh',reference,dict(referenced_items=different)),
                ('sealed',[marker],dict(sealed_prefix=dict(encrypted_content='sealed',items=pair))),
                ('sealed-fresh',[marker],dict(sealed_prefix=dict(encrypted_content='sealed',items=different)))]:
            flow = deepcopy(original)
            request = dict(base,input=inputs)
            if label in ('result','parent'):
                request['previous_response_id'] = 'resp_prior'
                for event in flow:
                    if 'response' in event:
                        event['response']['previous_response_id'] = 'resp_prior'
            expected = 'tool' if label in ('fresh','unseen','resolved-fresh','sealed-fresh') else 'rejected'
            add(family+'/'+label,request,flow,expected,history=history)
        # A simultaneous independent structured answer must not escape
        # through the asynchronous exception when the action is a repeat.
        async_case = previous[family+'/async/stream']
        events = [json.loads(s[6:]) for s in async_case['wire'].splitlines() if s.startswith('data: {')]
        for label, inputs in [('async',pair),('async-fresh',different)]:
            add(family+'/'+label,dict(async_case['body'],input=inputs),events,
                'rejected' if label=='async' else 'both',before='both')

    # Mutate only the application's copy while an SDK request is pending.
    # The lookup callback path is application-owned and starts after GET.
    for name, case in list(rows.items()):
        family, label, mode = name.split('/')
        if label in ('sealed','resolved') and case['mode'] != 'lookup':
            rows[family+'/mutate-'+label+'/'+mode] = dict(case, mutate=True)

    old = dict(type='local_shell_call', id='entry1', call_id='key1', status='completed',
               action=dict(type='exec', command=['read'], env={}))
    answer = dict(type='local_shell_call_output', id='out1', call_id='key1', output='ok', status='completed')
    for label, item_id, target in [('id-key','entry2','entry1'), ('key-id','key1','key2'),
                                   ('new','entry2','key2'), ('same','key2','key2')]:
        body, flow = BASE['tool']('function')
        body.update(input=[old,answer], tools=[dict(type='local_shell')])
        del body['text']
        item = dict(old, id=item_id, call_id=target)
        opened = dict(item, status='in_progress', action=dict(type='exec', command=[], env={}))
        flow[2:-1] = [dict(type='response.output_item.added', output_index=0, item=opened),
                      dict(type='response.output_item.done', output_index=0, item=item)]
        flow[-1]['response']['output'] = [item]
        add('local/'+label,body,flow,'completed' if label in ('new','same') else 'rejected',before='completed')

    # Historical device business. Keep the sealed parent and returned
    # child ID as recorded, including the actual saved GET and SSE payload.
    http = json.loads(gzip.decompress(BASE['QUERY'].read_bytes()))
    dispatch = json.loads(http['dispatch']['body'])
    saved = json.loads(http['saved']['body'])
    request, wire = http['answer']['request'], http['answer']['body']
    events = [json.loads(s[6:]) for s in wire.splitlines() if s.startswith('data: {')]
    assert request['previous_response_id'] == dispatch['id']
    assert request['input'][0]['call_id'] == dispatch['output'][1]['call_id']
    assert request['input'][0]['caller']['caller_id'] == saved['output'][0]['call_id']
    assert saved['output'][0]['type'] == 'program_output'
    assert saved['output'][-1]['content'][0]['text'] == '{"revision": 792}'
    add('record/answer',request,events,'answer','answer',saved=http['saved']['body'],raw=wire)
    return rows
