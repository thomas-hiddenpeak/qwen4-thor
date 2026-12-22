"""Registered client results before a real video response and a simulated next call."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / 'serve-prompt-declarations-20261223'

GOOD = ('named','custom','implicit','nulls','parts','parallel','narrow','ns','direct','custom-direct',
        'with-id','inherited-tools','same-name','changed-type','swapped','custom-parts','past-text')
BAD = ('wrong-call','wrong-type','wrong-name','wrong-namespace','twice','missing','orphan',
       'wrong-order','duplicate','unfinished','unfinished-output','custom-state','custom-result-status',
       'extra','bad-name','bad-id','program','bad-arguments','ambiguous','old-id','replay-call',
       'replay-item','custom-output-name','old-schema','changed-original','wrong-output','lost-status',
       'wrong-input','changed-arguments','wrong-id','changed-target','changed-status','interrupted')
LATE = ('previous-call','previous-item','wildcard','shadow','generated-replay','result-replay','replay-result-id')
PAGES = ('wrong-output','lost-status','wrong-input','changed-arguments','wrong-id','changed-target','changed-status')


def sample(base, stage, rule):
    s = deepcopy(base)
    later = stage == 'later'
    request = s['fv' if later else 'pv']['definition']['request']
    items = request['input']
    pos = len(items) + (len(s['before']['items']) if later else 0)
    data = [item for page in s['pages'] for item in page['data']]
    # Pending parent results can span a later developer declaration only
    # for asynchronous calls. Preserve the earlier raw trace separately.
    for entry in (s['pv']['definition']['request']['input'][1],s['before']['items'][1],data[1]):
        for tool in entry['tools']:
            tool['async'] = True
    for entry in (*s['source']['resource']['output'],*s['before']['items'][-2:],*data[3:5]):
        assert entry['type']=='function_call'
        entry['async'] = True
    key = 'cold'
    custom = rule.startswith('custom') or rule in ('wrong-input','lost-status')
    name = 'record'
    if rule in ('same-name','changed-type','old-schema','shadow'):
        name = 'version'
    if rule == 'replay-call':
        key = 'cnext' if later else 'cversion'
    if rule == 'previous-call':
        key = 'cversion'
    if custom:
        call = dict(type='custom_tool_call',name=name,call_id=key,input='{{ untouched }}')
        result = dict(type='custom_tool_call_output',call_id=key,output='past')
    else:
        call = dict(type='function_call',name=name,call_id=key,arguments='{}')
        result = dict(type='function_call_output',call_id=key,output='{"rev":794}')
    pair = [call,result]
    if rule == 'past-text':
        call['arguments'] = 'invalid original JSON'
    if rule == 'named':
        result.update(name=name)
    if rule in ('direct','custom-direct'):
        for item in pair:
            item.update(caller=dict(type='direct'))
    if rule == 'with-id':
        call.update(id='item_cold')
        result.update(id='item_completed_cold')
    if rule in ('implicit','wildcard','narrow','ambiguous','shadow','ns'):
        del result['call_id']
        if rule in ('implicit','narrow','shadow'):
            result.update(name=name)
        if rule == 'ns':
            call.update(namespace='docs')
            result.update(namespace='docs')
    if rule == 'nulls':
        call.update(caller=None)
        result.update(name=None,namespace=None,call_id=None,status=None,caller=None,id=None)
        if later:
            result['name'] = name
    if rule in ('parts','custom-parts'):
        result['output'] = [dict(type='input_text',text='file matched')]
    if rule in ('narrow','ambiguous','parallel'):
        pair.insert(1,dict(call,call_id='cold2',name='second'))
        extra = dict(type='function_call_output',call_id='cold2',output='other')
        pair.insert(2 if rule == 'parallel' else 3,extra)
    if rule in ('inherited-tools','swapped','changed-type','old-schema','interrupted'):
        # Later replacements must not change the invocation-time schema.
        tool = deepcopy(s['pv']['definition']['request']['input'][1]['tools'][0])
        tool['name'] = name
        declaration = dict(type='additional_tools',role='developer',tools=[tool])
        pair.insert(0,declaration)
        if rule in ('changed-type','old-schema','swapped','interrupted'):
            if rule != 'interrupted':
                call['async'] = tool['async'] = True
            pair.insert(2,dict(declaration,tools=[dict(type='custom',name=name)]))
        if rule == 'old-schema':
            result['output'] = '{"rev":"wrong"}'
    if rule == 'wrong-call':
        result['call_id'] = 'unknown'
    if rule == 'wrong-type':
        result['type'] = 'custom_tool_call_output'
    if rule in ('wrong-name','custom-output-name'):
        result['name'] = 'other'
    if rule == 'wrong-namespace':
        result['namespace'] = 'other'
    if rule == 'twice':
        pair.append(deepcopy(result))
    if rule == 'missing':
        pair.pop()
    if rule == 'orphan':
        pair.pop(0)
    if rule == 'wrong-order':
        pair.reverse()
    if rule == 'duplicate':
        pair.insert(1,dict(call,name='copy'))
    if rule in ('unfinished','custom-state'):
        call['status'] = 'incomplete' if rule == 'unfinished' else 'completed'
    if rule in ('unfinished-output','custom-result-status'):
        result['status'] = 'in_progress' if not custom else 'completed'
    if rule == 'extra':
        call['created_by'] = 'agent'
    if rule == 'bad-name':
        call['name'] = 'a<b'
    if rule == 'bad-id':
        result['id'] = 'illegal id'
    if rule == 'program':
        call['caller'] = result['caller'] = dict(type='program',caller_id='unknown')
    if rule == 'bad-arguments':
        call['arguments'] = []
    if rule == 'old-id':
        result['id'] = call['id'] = 'same'
    if rule == 'replay-item':
        call['id'] = s['next']['id'] if later else s['source']['resource']['output'][0]['id']
    if rule == 'previous-item':
        call['id'] = s['before']['items'][-1]['id']
    if rule == 'replay-result-id':
        result['id'] = s['next']['id']
    if rule == 'wrong-id':
        call['id'] = 'fixed_id'
    items.extend(pair)
    public = []
    for i,item in enumerate(pair):
        row = deepcopy(item)
        row['id'] = item.get('id') or 'item_history_'+str(i)
        if row['type'] != 'additional_tools':
            row['status'] = row.get('status') or 'completed'
        if row['type'] == 'function_call_output':
            row['call_id'] = row.get('call_id') or key
            for field in ('name','namespace'):
                if row.get(field) is None:
                    row.pop(field,None)
        public.append(row)
    if rule == 'changed-original':
        public[0]['arguments'] = '{"forged":true}'
    if not later:
        s['before']['items'][pos:pos] = deepcopy(public)
    data[pos:pos] = public
    if rule == 'wrong-output':
        public[-1]['output'] = 'changed'
    if rule == 'generated-replay':
        public[0]['id'] = s['next']['id']
    if rule == 'result-replay':
        public[-1]['id'] = s['next']['id']
    if rule == 'lost-status':
        del public[0]['status']
    if rule == 'wrong-input':
        public[0]['input'] = 'tampered'
    if rule == 'changed-arguments':
        public[0]['arguments'] = '{"other":1}'
    if rule == 'wrong-id':
        public[0]['id'] = 'mistaken'
    if rule == 'changed-target':
        public[-1]['call_id'] = 'cvideo'
    if rule == 'changed-status':
        public[-1]['status'] = 'incomplete'
    limit = s['limit']
    s['pages'] = []
    for i in range(0,len(data),limit):
        page = data[i:i+limit]
        s['pages'].append(dict(object='list',data=page,first_id=page[0]['id'],last_id=page[-1]['id'],
                               has_more=i+limit<len(data)))
    s['calls'] = 1+len(s['pages'])
    s['outcome'] = 'ok' if rule in GOOD else 'invalid'
    return s


def cases():
    base = runpy.run_path(str(PREVIOUS/'dispatch.py'))['cases']()
    return {mode+'/'+stage+'/'+rule:sample(base[mode+'/custom'],stage,rule)
            for mode in ('get','key','ok') for stage in ('parent','later')
            for rule in GOOD+BAD+LATE
            if (mode != 'ok' or rule in GOOD+PAGES+('generated-replay','result-replay','replay-item','replay-call','replay-result-id'))
            and (stage != 'parent' or rule not in LATE+('changed-type',))
            and (stage != 'later' or rule not in ('changed-original',))
            and not (stage=='parent' and mode=='ok' and rule in ('replay-item','replay-call'))}
