"""Inert terminal diagnostics for every non-MCP tool snapshot family."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

FILES = Path(__file__).resolve().parent.parent / 'serve-responses-file-search-cpu-20261112/native-file-search-sdk'


def snapshots():
    # One finished item of each non-MCP family accepted by the Responses reader.
    # Command, patch and code values are inert fixture data.
    call = dict(type='function_call', id='agentskill_a', call_id='skill_read', name='read_skill_file',
                arguments='{}', status='completed')
    result = dict(type='function_call_output', id='agentskill_b', call_id='skill_read',
                  name='read_skill_file', output='{"path":"notes"}', status='completed')
    yield 'session-input', [call, result], 0, dict(arguments='{"path":"other"}')
    yield 'session-result', [call, result], 1, dict(output='{}')
    search = dict(type='tool_search_call', id='ts_1', execution='server', status='completed',
                  call_id=None, arguments=dict(paths=['read']))
    match = dict(type='tool_search_output', id='tso_1', execution='server', status='completed',
                 call_id=None, tools=[dict(type='function', name='read', defer_loading=True)])
    yield 'discover', [search, match], 0, dict(arguments=dict(paths=['other']))
    yield 'discovery-result', [search, match], 1, dict(tools=[])
    program = dict(type='program', id='p', call_id='p1', code='pass', fingerprint='fp')
    finish = dict(type='program_output', id='end', call_id='p1', status='completed', result='ok')
    yield 'program', [program, finish], 0, dict(code='changed')
    yield 'program-result', [program, finish], 1, dict(result='changed')
    for item, change in [
            (dict(type='apply_patch_call', id='ap', call_id='patch', status='completed',
                  operation=dict(type='update_file', path='notes', diff='+a')),
             dict(operation=dict(type='update_file', path='notes', diff='+b'))),
            (dict(type='local_shell_call', id='local', call_id='request', status='completed',
                  action=dict(type='exec', command=['read'], env={})),
             dict(action=dict(type='exec', command=['other'], env={}))),
            (dict(type='file_search_call', id='fs', status='completed', queries=['PLE'], results=None),
             dict(queries=['other'])),
            (dict(type='web_search_call', id='ws', status='completed', action=dict(type='search', query='PLE', queries=['PLE'])),
             dict(action=dict(type='search', query='other', queries=['other']))),
            (dict(type='code_interpreter_call', id='ci', status='completed', container_id='box',
                  code='a=1', outputs=None), dict(code='a=2'))]:
        yield item['type'], [item], 0, change
    shell = dict(type='shell_call', id='s', call_id='run', status='completed',
                 action=dict(commands=['pwd']), environment=dict(type='container_reference', container_id='box'))
    line = dict(stdout='ok', stderr='', outcome=dict(type='exit', exit_code=0))
    output = dict(type='shell_call_output', id='so', call_id='run', status='completed', output=[line])
    yield 'commands', [shell, output], 0, dict(action=dict(commands=['other']))
    yield 'command-result', [shell, output], 1, dict(output=[dict(line, stdout='other')])
    identity = dict(call_id='c', agent=dict(agent_name='main'), action='wait_agent')
    ask = dict(identity, type='multi_agent_call', id='a', arguments='{"target":"main/reader"}')
    part = dict(type='output_text', text='{"agent_name":"main/reader","parent":"main","status":"interrupted"}')
    answer = dict(identity, type='multi_agent_call_output', id='b', output=[part])
    yield 'agent', [ask, answer], 0, dict(id='other')
    yield 'agent-result', [ask, answer], 1, dict(id='other')


def append(add, base):
    checked_changes = {'file_search_call', 'web_search_call', 'command-result',
                       'code_interpreter_call', 'agent', 'agent-result'}
    source = dict(id='resp_886', object='response',
                  usage=dict(input_tokens=5, output_tokens=2, total_tokens=7,
                             input_tokens_details=dict(cached_tokens=0),
                             output_tokens_details=dict(reasoning_tokens=0)))
    for tag, output, index, patch in snapshots():
        entry = output[index]
        event = dict(type='response.output_item.done', output_index=index, item=entry)
        if 'agent' in entry:
            event['agent'] = entry['agent']
        changed = deepcopy(output)
        changed[index].update(patch)
        dropped = output[:index] + output[index+1:]
        for status in ('failed', 'incomplete', 'cancelled'):
            key = f'hosted-{tag}-{status}'
            opts = dict(status=status, lookup=status == 'cancelled', after=8)
            prefix = [None] * 9 + [event]  # Only sequence 9 is transmitted.
            add(key, {}, source, prefix, output, **opts)
            add(key + '-changed', {}, source, prefix, changed, conflict=True,
                prior_reject=status == 'cancelled' or tag in checked_changes, **opts)
            add(key + '-lost', {}, source, prefix, dropped, conflict=True,
                prior_reject=status == 'cancelled' or tag in ('commands', 'agent'), **opts)

    # The public MCP policy must survive a tool-search suffix. No endpoint
    # or connection fields are needed to compare the two public records.
    rule = dict(tool_names=['read'], read_only=True)
    mcp = dict(type='mcp', server_label='docs', defer_loading=True,
               allowed_tools=rule, require_approval=dict(always=rule))
    query = dict(type='tool_search_call', id='ts', execution='server', call_id=None,
                 status='completed', arguments=dict(paths=['docs']))
    result = dict(type='tool_search_output', id='tso', execution='server',
                  call_id=None, status='completed', tools=[mcp])
    event = dict(type='response.output_item.done', output_index=1, item=result)
    for state in ('failed', 'incomplete', 'cancelled'):
        for label, change in [('same', {}), ('approval', dict(require_approval='never')),
                              ('filter', dict(allowed_tools=dict(rule, tool_names=['other'])))]:
            add('hosted-mcp-discovery-' + state + '-' + label, {}, source, [None] * 9 + [event],
                [query, dict(result, tools=[dict(mcp, **change)])], after=8, status=state,
                lookup=state == 'cancelled', conflict=label != 'same')

    answer = json.loads(gzip.decompress(base['QUERY'].read_bytes()))['answer']
    events = [json.loads(row.split('data: ')[1]) for row in answer['body'].strip().split('\r\n\r\n')]
    assert events[3]['type'] == 'response.output_item.done' and events[3]['item']['type'] == 'program_output'
    examples = [('query', answer['request'], events, 4)]
    for name in ('included', 'hidden'):
        events = [json.loads(line[5:]) for line in (FILES / (name + '.wire')).read_bytes().splitlines()
                  if line.startswith(b'data: {')]
        body = json.loads((FILES / (name + '.request.json')).read_bytes())
        assert events[6]['type'] == 'response.output_item.done' and events[6]['item']['type'] == 'file_search_call'
        examples.append((name, body, events, 7))
    for label, body, events, cut in examples:
        source = events[-1]['response']
        seen = events[cut-1]['item']
        assert seen == source['output'][0]
        for lookup in (True, False):
            key = f'native-{label}-{lookup}'
            add(key, body, source, events[:cut], [seen], lookup=lookup, previous=1)
            add(key + '-lost', body, source, events[:cut], [], lookup=lookup, conflict=True, previous=1)
            replacement = dict(type='message', role='assistant', content=[], id='removed', status='completed')
            add(key + '-replaced', body, source, events[:cut], [replacement],
                lookup=lookup, conflict=True, previous=1)
