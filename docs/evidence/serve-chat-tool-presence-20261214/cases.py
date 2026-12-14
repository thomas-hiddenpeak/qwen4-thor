"""Deterministic conditional requests. Only read original files, never invoke a tool."""
from copy import deepcopy
import json

PUBLISHED = set("""
    audio frequency_penalty logit_bias logprobs max_completion_tokens max_tokens
    metadata modalities moderation n prediction presence_penalty prompt_cache_key
    prompt_cache_retention reasoning_effort safety_identifier seed service_tier
    stop store stream stream_options temperature top_p user verbosity
""".split())
EXTRA = set("function_call functions response_format top_logprobs web_search_options".split())
ERROR = set("messages model parallel_tool_calls prompt_cache_options tool_choice".split())


def requests(source):
    follow = json.loads((source/'tool-final.request.json').read_bytes())
    original = json.loads((source/'parallel.request.json').read_bytes())
    calls = {}
    for line in (source/'parallel.wire').read_bytes().splitlines():
        if not line.startswith(b'data: {'):
            continue
        for choice in json.loads(line[6:])['choices']:
            for part in choice['delta'].get('tool_calls', []):
                key = part['index']
                if key not in calls:
                    calls[key] = dict(id=part['id'], type=part['type'], function=dict(name='',arguments=''))
                for field, text in part['function'].items():
                    calls[key]['function'][field] += text
    assert list(calls) == [0,1]
    assert [json.loads(call['function']['arguments'])['path'] for call in calls.values()] == [
        'docs/MODEL.md','docs/ARCHITECTURE.md']
    head = dict(model=original['model'], tools=original['tools'], messages=original['messages'])
    history = dict(model=follow['model'], tools=follow['tools'], messages=follow['messages'])
    declaration = head['tools'][0]['function']
    both = dict(head, messages=head['messages'] + [dict(role='assistant', tool_calls=list(calls.values()))] +
                [dict(role='tool', tool_call_id=call['id'], content='fixture-'+str(i))
                 for i, call in calls.items()])
    question, previous, reply, instruction = history['messages']
    old = dict(model=head['model'], functions=[{k:v for k,v in declaration.items() if k != 'strict'}], messages=[
        question,dict(role='assistant', function_call=previous['tool_calls'][0]['function']),
        dict(role='function', name=declaration['name'], content=reply['content']),instruction])
    rows = {}
    for name, body in [('declare', head), ('history', history), ('parallel', both), ('legacy', old)]:
        rows[name+'/base'] = body
        for key in sorted(PUBLISHED | ERROR | (EXTRA if name != 'legacy' else EXTRA-{'functions'}) | (
                {'tools'} if name=='legacy' else set())):
            rows[name+'/null.'+key] = {**body, key:None}
        rows[name+'/all'] = {**body, **dict.fromkeys(PUBLISHED)}
        rows[name+'/serial'] = dict(body, parallel_tool_calls=False)
        rows[name+'/concurrent'] = dict(body, parallel_tool_calls=True)
        rows[name+'/stream'] = dict(body, stream=True,stream_options={'include_usage':True})
        key = 'function_call' if name == 'legacy' else 'tool_choice'
        for mode in ('auto','none'):
            rows[name+'/'+mode] = {**body, key:mode}
        named = dict(name=declaration['name'])
        rows[name+'/named'] = {**body, key:named if name == 'legacy' else dict(type='function', function=named)}
        if name != 'legacy':
            rows[name+'/allowed'] = dict(body, tool_choice=original['tool_choice'])
            rows[name+'/required'] = dict(body, tool_choice='required')
            for field in ('description','strict','name','parameters'):
                variant = deepcopy(body)
                variant['tools'][0]['function'][field] = None
                rows[name+'/function.'+field] = variant
            for key in ('description', 'parameters', 'strict'):
                variant = deepcopy(body)
                del variant['tools'][0]['function'][key]
                rows[name+'/omit.'+key] = variant
            no_strict = deepcopy(body)
            no_strict['tools'][0]['function']['strict'] = False
            rows[name+'/strict.false'] = no_strict
        else:
            rows[name+'/modern.strict'] = dict(body, functions=[declaration])
        if name != 'declare':
            if name != 'legacy':
                rows[name+'/omit.tools'] = {k:v for k,v in body.items() if k!='tools'}
                rows[name+'/empty.tools'] = dict(body, tools=[])
                rows[name+'/null.tools'] = dict(body, tools=None)
            for field in ('content','refusal','audio','name') + (() if name=='legacy' else ('function_call',)):
                variant = deepcopy(body)
                variant['messages'][1][field] = None
                rows[name+'/assistant.'+field] = variant
            if name == 'history':
                variant = deepcopy(body)
                del variant['messages'][1]['content']
                rows[name+'/assistant.omit'] = variant
            for field in ('content','name') if name=='legacy' else ('content','tool_call_id'):
                variant = deepcopy(body)
                variant['messages'][-1 if name == 'parallel' else 2][field] = None
                rows[name+'/reply.'+field] = variant
    # Preserve legacy assistant.function_call and role=function as received.
    # Make the desired NEW output dialect explicit in the request controls.
    participant = deepcopy(history['messages'])
    participant[2]['name'] = declaration['name']
    for label, messages in [('migrate', old['messages']), ('modern', history['messages']),
                            ('participant', participant)]:
        modern = dict(model=head['model'], messages=messages,
                      tools=[dict(type='function',function=declaration)],
                      parallel_tool_calls=True)
        rows[label+'/auto'] = modern
        rows[label+'/named'] = dict(modern, tool_choice=dict(type='function', function=named))
        rows[label+'/required'] = dict(modern, tool_choice='required')
        rows[label+'/none'] = dict(modern, tool_choice='none')
        rows[label+'/serial'] = dict(modern, parallel_tool_calls=False)
        rows[label+'/stream'] = dict(modern, stream=True,stream_options={'include_usage':True})
    return rows
