"""Follow a checked project release through a real Assistants function call in each SDK."""
import json
import re
from urllib.parse import parse_qsl

from .agent_registry_business import MODEL, projection
from .producer_sdk_evidence import require


THREAD = '/threads/{thread_id}'
RUNS = THREAD + '/runs'
RUN = RUNS + '/{run_id}'
STEPS = RUN + '/steps'
OPS = {
    ('assistants', 'create'): ('POST', '/assistants', None, ()),
    ('assistants', 'delete'): ('DELETE', '/assistants/{assistant_id}', 'assistant_id', ()),
    ('threads', 'create'): ('POST', '/threads', None, ()),
    ('threads', 'delete'): ('DELETE', THREAD, 'thread_id', ()),
    ('threads', 'create_and_run'): ('POST', '/threads/runs', None, ()),
    ('runs', 'create'): ('POST', RUNS, 'thread_id', ()),
    ('runs', 'list'): ('GET', RUNS, 'thread_id', ()),
    ('runs', 'retrieve'): ('GET', RUN, 'run_id', ('thread_id',)),
    ('runs', 'update'): ('POST', RUN, 'run_id', ('thread_id',)),
    ('runs', 'cancel'): ('POST', RUN + '/cancel', 'run_id', ('thread_id',)),
    ('runs', 'submit_tool_outputs'): ('POST', RUN + '/submit_tool_outputs', 'run_id', ('thread_id',)),
    ('steps', 'list'): ('GET', STEPS, 'run_id', ('thread_id',)),
    ('steps', 'retrieve'): ('GET', STEPS + '/{step_id}', 'step_id', ('thread_id', 'run_id')),
    ('messages', 'list'): ('GET', THREAD + '/messages', 'thread_id', ()),
}
FUNCTION = {'name': 'get_release', 'description': 'Read the Q4T release revision from its publication receipt.',
            'parameters': {'type': 'object', 'properties': {}, 'additionalProperties': False}, 'strict': False}
NAMED = {'type': 'function', 'function': {'name': FUNCTION['name']}}
POLL_LIMIT = 30
MAX_REQUESTS = 85


def sdk_projection(value):
    # Python SDK types expose sampling values 0 and 1 as 0.0 and 1.0.
    # Canonicalize only those numeric fields. Keep booleans, nulls and keys.
    def normalize(item):
        if isinstance(item, list):
            return [normalize(x) for x in item]
        if isinstance(item, dict):
            return {k: int(v) if k in ('temperature', 'top_p') and
                    isinstance(v, float) and v.is_integer() else normalize(v)
                    for k,v in item.items()}
        return item
    return projection(normalize(value))


def identity(value, prefix):
    require(bool(re.fullmatch(prefix+r'[A-Za-z0-9_-]+', value)), 'Invalid '+prefix+' identity')
    return value


def page(value):
    rows = value['data']
    require(value['object'] == 'list' and value['has_more'] is False and
            value['first_id'] == (rows[0]['id'] if rows else '') and
            value['last_id'] == (rows[-1]['id'] if rows else ''), 'Invalid page boundary')
    return rows


class RunClient:
    def __init__(self, name, exchange, catalog, contract, wait):
        self.name = name
        self.exchange = exchange
        self.catalog = catalog
        self.contract = contract
        self.wait = wait
        self.rows = []
        self.traces = set()

    def call(self, resource, op, *, fields=None, role='owner', status=200, **ids):
        method, template, positional, keywords = OPS[resource, op]
        fields = fields or {}
        path = template.format_map(ids)
        require(len(self.rows) < MAX_REQUESTS, 'Assistants SDK request budget exhausted')
        reply = self.exchange(dict(resource=resource, op=op, verb=method, path=path, role=role, fields=fields,
                                   ident=ids.get(positional), parents={k:ids[k] for k in keywords},
                                   expected_error=status if status >= 400 else None))
        wire = reply['wire']
        require((wire['method'], wire['path'], wire['status'], wire['role'], wire['beta'], wire['mime']) ==
                (method, '/v1'+path, status, role, 'assistants=v2', 'application/json'),
                f'{self.name} {resource}.{op} response, tenant or beta header differs')
        require(isinstance(wire['trace'], str) and wire['trace'] and wire['trace'] not in self.traces,
                'Assistants HTTP request identity missing or reused')
        self.traces.add(wire['trace'])
        params = sorted((k,str(v)) for k,v in fields.items()) if method == 'GET' else []
        require(sorted(parse_qsl(wire['query'],strict_parsing=True,keep_blank_values=True)) == params,
                'Assistants request query differs')
        if op == 'cancel':
            require(wire['body'] in (None,{}), 'Unexpected cancellation body')
        else:
            require(wire['body'] == (fields if method=='POST' else None), 'Assistants request body differs')
        require(self.catalog.match(wire,client=self.name) == (method,template), 'Wrong Assistants operation')
        obj = wire['reply']
        if self.contract:
            checked = self.contract.check(wire,obj,client=self.name)
            require(checked[:2] == (method,template) and (status>=400 or checked[2]=='operation'),
                    'Unexpected Assistants response schema')
        if status >= 400:
            require(isinstance(obj.get('error',{}).get('code'),str) and obj['error']['message'],
                    'Rejected Assistants request lacks an application error')
        require(reply['projection'] == sdk_projection(None if status>=400 else obj), 'SDK and wire data differ')
        self.rows.append(dict(wire,schema=template,sdk_projection=reply['projection']))
        return obj

    def settle(self, row, expected, assistant, thread):
        run = identity(row['id'], 'run_')
        for attempt in range(POLL_LIMIT):
            require((row['object'], row['id'], row['assistant_id'], row['thread_id']) ==
                    ('thread.run', run, assistant, thread), 'Run identity or parent changed')
            if row['status'] == expected:
                return row
            require(row['status'] in ('queued','in_progress'), 'Unexpected Assistants run terminal')
            if attempt + 1 < POLL_LIMIT:
                self.wait()
                row = self.call('runs','retrieve',thread_id=thread,run_id=run)
        raise ValueError('Assistants run did not reach '+expected)

    def action(self, row, assistant, thread):
        ready = self.settle(row,'requires_action',assistant,thread)
        value = ready['required_action']
        require(value['type']=='submit_tool_outputs','Unexpected required action')
        calls = value['submit_tool_outputs']['tool_calls']
        require(len(calls)==1 and calls[0]['type']=='function','Unexpected number or kind of tool calls')
        call = calls[0]
        require(call['function']['name']==FUNCTION['name'] and json.loads(call['function']['arguments'])=={},
                'Wrong release lookup function or arguments')
        return ready,identity(call['id'],'call_')


def scenario(client, release, resolve_release=None):
    call = client.call
    require(type(release) is int and release > 0, 'Missing release revision')
    bot = call('assistants','create',fields={'model':MODEL,'temperature':0,'reasoning_effort':'none',
        'instructions':'Call get_release to read the project release. Once you receive the result answer with just its integer.',
        'tools':[{'type':'function','function':FUNCTION}]})
    assistant = identity(bot['id'],'asst_')
    require(bot['object']=='assistant' and bot['model']==MODEL and bot['tools'][0]['function']['name']==FUNCTION['name'],
            'Assistant creation lost the configured tool')
    prompt = {'role':'user','content':'What is the current Q4T release revision?'}
    thread = identity(call('threads','create',fields={'messages':[prompt]})['id'],'thread_')
    require(not page(call('runs','list',thread_id=thread)), 'New thread already has runs')
    settings = {'assistant_id':assistant,'tool_choice':NAMED,'max_completion_tokens':256}
    started = call('runs','create',thread_id=thread,fields=settings)
    ready,tool = client.action(started,assistant,thread)
    run = ready['id']
    scope = {'thread_id':thread,'run_id':run}
    metadata = {'sdk':client.name,'purpose':'release lookup'}
    require(call('runs','update',**scope,fields={'metadata':metadata})['metadata']==metadata,
            'Run metadata was not updated')
    call('runs','retrieve',**scope,role='peer',status=404)
    call('runs','submit_tool_outputs',**scope,fields={'tool_outputs':[{'tool_call_id':'call_unknown','output':'0'}]},status=400)
    unchanged = call('runs','retrieve',**scope)
    require(unchanged['required_action']==ready['required_action'] and unchanged['status']=='requires_action',
            'Rejected tool output replaced the outstanding call')
    pending, = page(call('steps','list',**scope))
    step = identity(pending['id'],'step_')
    require(pending['status']=='in_progress' and pending['thread_id']==thread and pending['run_id']==run,
            'Pending tool step has the wrong state or parent')
    record = call('steps','retrieve',step_id=step,**scope)
    require(record==pending and record['step_details']['type']=='tool_calls'
            and record['step_details']['tool_calls'][0]['id']==tool, 'Tool step does not match the requested call')
    call('steps','retrieve',step_id=step,**scope,role='peer',status=404)
    observed = resolve_release() if resolve_release is not None else release
    require(type(observed) is int and observed == release, 'Publication changed before tool settlement')
    result = str(observed)
    resumed = call('runs','submit_tool_outputs',**scope,fields={'tool_outputs':[{'tool_call_id':tool,'output':result}]})
    done = client.settle(resumed,'completed',assistant,thread)
    require(done['id']==run and done['metadata']==metadata and done['required_action'] is None
            and done['usage']['prompt_tokens']>0 and done['usage']['completion_tokens']>0,
            'Completed run lost its identity, metadata, or actual usage')
    message, = page(call('messages','list',thread_id=thread,fields={'run_id':run}))
    answer = ''.join(p['text']['value'] for p in message['content'] if p['type']=='text').strip()
    require(message['role']=='assistant' and message['thread_id']==thread and message['run_id']==run and answer==result,
            'Assistant did not return the revision from the tool')
    steps = page(call('steps','list',**scope,fields={'order':'asc'}))
    require(len(steps)==2 and steps[0]['id']==step and all(x['status']=='completed' and x['run_id']==run
            and x['thread_id']==thread for x in steps), 'Wrong terminal run steps or ordering')
    used, = steps[0]['step_details']['tool_calls']
    require(used['id']==tool and used['function']['name']==FUNCTION['name'] and used['function']['output']==result
            and steps[1]['step_details']['message_creation']['message_id']==message['id'],
            'Final run steps do not link the function output to the assistant message')
    call('runs','submit_tool_outputs',**scope,fields={'tool_outputs':[]},status=409)
    listed, = page(call('runs','list',thread_id=thread,fields={'limit':1}))
    require(listed==done,'Run list did not return the completed original')
    second = call('threads','create_and_run',fields=dict(settings,thread={'messages':[prompt]}))
    second_thread = identity(second['thread_id'],'thread_')
    cancellable,second_tool = client.action(second,assistant,second_thread)
    other = {'thread_id':second_thread,'run_id':cancellable['id']}
    require(thread!=second_thread and run!=other['run_id'] and tool!=second_tool,'New thread or call reused an earlier ID')
    cancelled=client.settle(call('runs','cancel',**other),'cancelled',assistant,second_thread)
    require(cancelled['id']==other['run_id'] and cancelled['cancelled_at']>0 and cancelled['required_action'] is None,
            'Cancellation did not settle the requested run')
    stopped,=page(call('steps','list',**other))
    require(stopped['status']=='cancelled' and stopped['run_id']==other['run_id'] and
            stopped['step_details']['tool_calls'][0]['id']==second_tool, 'Cancelled run lost its tool step')
    call('runs','retrieve',thread_id=second_thread,run_id=run,status=404)
    for tid in (thread,second_thread):
        removed=call('threads','delete',thread_id=tid)
        require(removed['id']==tid and removed['object']=='thread.deleted' and removed['deleted'] is True,
                'Wrong thread was deleted')
    removed=call('assistants','delete',assistant_id=assistant)
    require(removed=={'id':assistant,'object':'assistant.deleted','deleted':True},'Wrong assistant was deleted')
    return dict(sdk=client.name,mode='resource',release=release,assistant=assistant,threads=[thread,second_thread],
                runs=[run,other['run_id']],tool_calls=[tool,second_tool],step=step,
                message=message['id'],answer=answer,requests=client.rows)


def verify_actor(actor,sdk,catalog,contract=None):
    rows=iter(actor['requests'])
    def exchange(_):
        row=next(rows)
        return {'wire':{k:v for k,v in row.items() if k not in ('schema','sdk_projection')},
                'projection':row['sdk_projection']}
    replica=scenario(RunClient(sdk,exchange,catalog,contract,lambda:None),actor['release'])
    require(next(rows,None) is None and replica==actor,'Extra or changed Assistants exchange')
    return replica['requests']
