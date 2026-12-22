"""The same stored video result followed by another client call."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent


def dispatch(original, rule):
    row = deepcopy(original)
    change = dict(type='custom', name='version')
    function = dict(type='function', name='version', strict=True,
                    parameters=dict(type='object', properties=dict(next=dict(type='integer')),
                                    required=['next'], additionalProperties=False))
    fn = dict(type='function_call', name='version', arguments='{}')
    custom = dict(type='custom_tool_call', name='version', input='new lookup')
    call = dict(custom if rule in ('custom','default','explicit','late-page') else fn,
                call_id='cnext', id='item_next', status='completed')
    body = row['body']
    template = row['fv']['definition']['request']
    body.update(tool_choice='auto',text=dict(format=dict(type='text')))
    tools = []
    if rule in ('default','explicit','default-old','unknown'):
        template['tools'] = [change]
        tools = template['tools']
        if rule == 'explicit':
            body['tools'] = tools = []
        if rule == 'unknown':
            call.update(name='never_declared')
    else:
        if rule in ('new-args','old-args'):
            change = function
            if rule == 'new-args':
                call['arguments'] = '{"next":1}'
        add = dict(type='additional_tools', role='developer', tools=[change])
        template['input'].append(add)
        data = [item for page in row['pages'] for item in page['data']]
        pos = len(row['before']['items'])+1
        saved = dict(deepcopy(add), id='item_change')
        if rule == 'late-page':
            saved['tools'] = [function]
        data.insert(pos, saved)
        row['pages'] = []
        limit = row['limit']
        for i in range(0, len(data), limit):
            items = data[i:i+limit]
            row['pages'].append(dict(object='list', data=items, first_id=items[0]['id'],
                                     last_id=items[-1]['id'], has_more=i+limit < len(data)))
    row['calls'] = 1+len(row['pages'])
    row['outcome'] = 'ok' if rule in ('custom','new-args','default') else 'invalid'
    row['next'] = call
    stream = isinstance(row['reply'], str)
    if stream:
        events = [json.loads(v.split('data: ',1)[1]) for v in row['reply'].split('\r\n\r\n') if v]
        frames = row.get('prefix', [])+events
        snapshots = [e['response'] for e in frames if 'response' in e]
    else:
        snapshots = [row['reply']]
    for snap in snapshots:
        snap.update(text=dict(format=dict(type='text'),verbosity='medium'),tool_choice='auto',tools=tools)
    snapshots[-1]['output'] = [call]
    if stream:
        name, field = ('function_call_arguments','arguments') if 'arguments' in call else ('custom_tool_call_input','input')
        args = dict(output_index=0, item_id=call['id'])
        pending = dict(call, status='in_progress', **{field:''})
        frames = frames[:3]+[
            dict(type='response.output_item.added',output_index=0,item=pending),
            dict(type='response.'+name+'.delta',**args,delta=call[field]),
            dict(type='response.'+name+'.done',**args,**{field:call[field]}),
            dict(type='response.output_item.done',output_index=0,item=call),
            dict(type='response.completed',response=snapshots[-1])]
        for i, frame in enumerate(frames):
            frame['sequence_number'] = i
        data = frames[len(row.get('prefix', [])):]
        row['reply'] = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in data)
    return row


def cases():
    source = runpy.run_path(str(HERE/'declarations.py'))['cases']()
    return {mode+'/'+rule: dispatch(source[mode+'/'+('ordinary' if rule in
            ('default','default-old','explicit','unknown') else 'extra')],rule)
            for mode in ('get','key','ok')
            for rule in ('custom','old','new-args','old-args','default','default-old','explicit','unknown','late-page')}
