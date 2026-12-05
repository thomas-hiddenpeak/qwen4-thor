"""Check official Assistants stream helpers against their original per-request SSE bytes."""
import json
import re
from pathlib import Path

from .assistant_tool_business import FUNCTION, NAMED
from .agent_registry_business import MODEL
from .producer_sdk_evidence import require


ASSISTANT = dict(model=MODEL, temperature=0, reasoning_effort='none',
                 instructions='Call get_release to read the project release. Once you receive the result answer with just its integer.',
                 tools=[{'type': 'function', 'function': FUNCTION}])
QUESTION = {'role': 'user', 'content': 'What is the current Q4T release revision?'}
NAMED_RUN = {'tool_choice': NAMED, 'max_completion_tokens': 256}
ORDINARY = dict(instructions='Answer arithmetic requests with only the decimal number.',
                additional_messages=[{'role': 'user', 'content': 'Compute 17 + 25. Reply only with the decimal number.'}],
                tool_choice='none', max_completion_tokens=256)
ROUTES = ('/threads/runs', '/threads/{thread_id}/runs/{run_id}/submit_tool_outputs',
          '/threads/{thread_id}/runs')


def events(data):
    # Retain the boundary and relative order of every typed event and the final DONE.
    lines = data.decode().replace('\r\n', '\n')
    require(lines.endswith('\n\n'), 'truncated Assistants stream')
    result = []
    for packet in lines[:-2].split('\n\n'):
        fields = packet.splitlines()
        require(len(fields) == 2 and fields[0].startswith('event: ') and fields[1].startswith('data: '),
                'invalid Assistants SSE fields')
        name, payload = fields[0][7:], fields[1][6:]
        result.append((name, payload if payload == '[DONE]' else json.loads(payload)))
    require(result and result.pop() == ('done', '[DONE]') and
            all(name != 'done' and isinstance(data, dict) for name, data in result), 'invalid Assistants stream terminal')
    return result


def text_content(message):
    return ''.join(part['text']['value'] for part in message['content'] if part['type'] == 'text')


def verify(actor, packets):
    requests = actor['requests']
    require(len(packets) == len(requests) == 5 and len(actor['streams']) == 3,
            'incomplete Assistants cycle')
    created, submitted, continued = [s['run'] for s in actor['streams']]
    bot, tid, rid = actor['assistant'], created['thread_id'], created['id']
    require(re.fullmatch(r'asst_[\w-]+', bot) and re.fullmatch(r'thread_[\w-]+', tid)
            and re.fullmatch(r'run_[\w-]+', rid) and isinstance(actor['revision'], int), 'invalid Run identity')
    path = '/v1/threads/' + tid + '/runs'
    trace_ids = [r['trace'] for r in requests]
    require(len(set(trace_ids)) == 5 and all(re.fullmatch(r'req-[0-9a-f]{32}', t) for t in trace_ids),
            'invalid or duplicate Assistants request ID')
    require([r['path'] for r in requests] ==
            ['/v1/assistants', '/v1/threads/runs', path+'/'+rid, path+'/'+rid+'/submit_tool_outputs', path]
            and [r['method'] for r in requests] == ['POST','POST','GET','POST','POST']
            and [r['status'] for r in requests] == [200,200,404,200,200]
            and all(not r['query'] for r in requests), 'wrong HTTP method, identity or status')
    sdk = actor['sdk']
    lang, version = sdk.split('-', 1)
    require(all(r['version'] == version and r['lang'] == ('python' if lang == 'python' else 'js')
                for r in requests) and (lang != 'python' or actor['strict'] is True), 'SDK identity differs')
    require([r['media'] for r in requests] == ['application/json','text/event-stream','application/json',
                                                'text/event-stream','text/event-stream'], 'unexpected response media')
    requests_json = [json.loads(req) if req else None for req, _ in packets]
    require(requests_json[0] == ASSISTANT and requests_json[1] ==
            dict(NAMED_RUN, assistant_id=bot, thread={'messages':[QUESTION]}, stream=True) and
            requests_json[2] is None and requests_json[4] == dict(ORDINARY, assistant_id=bot, stream=True),
            'Assistants SDK request fields differ')
    require(json.loads(packets[0][1])['id'] == bot and actor['error']['class'] == 'NotFoundError'
            and json.loads(packets[2][1])['error']['code'] == actor['error']['code']
            and actor['error']['code'], 'SDK error or assistant response differs')
    calls = created['required_action']['submit_tool_outputs']['tool_calls']
    require(created['status'] == 'requires_action' and len(calls) == 1 and
            calls[0]['function']['name'] == 'get_release' and json.loads(calls[0]['function']['arguments']) == {},
            'missing actual release tool call')
    call = calls[0]
    require(requests_json[3] == {'tool_outputs':[{'tool_call_id':call['id'],'output':str(actor['revision'])}],'stream':True}
            and submitted['id'] == rid and continued['id'] != rid and
            all(o['thread_id'] == tid and o['assistant_id'] == bot for o in (created,submitted,continued)),
            'tool submission or continuation did not use the original resource')
    streams = []
    for phase, slot in enumerate((1,3,4)):
        typed = actor['streams'][phase]
        raw = events(packets[slot][1])
        sequence = [n for n,_ in raw]
        terminal = 'thread.run.requires_action' if phase == 0 else 'thread.run.completed'
        require(sequence == typed['events'] and sequence[-1] == terminal and sequence.count(terminal) == 1
                and 'error' not in sequence, 'typed event sequence differs from the original wire')
        require(raw[-1][1] == typed['run'], 'final SDK Run differs from its SSE data')
        # Python retains steps created during this subscription. Node also
        # snapshots the prior pending step when the submit stream completes it.
        snapshot_events = {'thread.run.step.created'}
        if lang == 'node':
            snapshot_events.add('thread.run.step.completed')
        expected_steps = {obj['id'] for name, obj in raw if name in snapshot_events}
        require(len(typed['steps']) == len(expected_steps) and set(typed['steps']) == expected_steps,
                'SDK step snapshots differ from its recorded events')
        if phase == 0:
            require(raw[0][0] == 'thread.created' and raw[0][1]['id'] == tid, 'missing atomic thread creation')
            pieces = [tool for name,obj in raw if name == 'thread.run.step.delta'
                      for tool in obj['delta'].get('step_details',{}).get('tool_calls',[])]
            require(any(p.get('id') == call['id'] and p['function'].get('name') == 'get_release' for p in pieces)
                    and ''.join(p['function'].get('arguments','') for p in pieces) == call['function']['arguments'],
                    'tool arguments or call ID lost across deltas')
        else:
            messages = [obj for name,obj in raw if name == 'thread.message.completed']
            require(len(messages) == len(typed['messages']) == 1 and messages[0]['id'] == typed['messages'][0]['id']
                    and messages[0]['run_id'] == typed['run']['id'], 'message snapshot identity differs')
            parts = [part['text']['value'] for name,obj in raw if name == 'thread.message.delta'
                     for part in obj['delta'].get('content',[]) if part.get('type') == 'text']
            text = text_content(messages[0])
            expected = str(actor['revision']) if phase == 1 else '42'
            require(parts and ''.join(parts) == text == text_content(typed['messages'][0])
                    and text.strip() == expected and typed['run']['usage']['completion_tokens'] > 0,
                    'message deltas, answer or actual model usage differ')
            if phase == 1:
                closed = [tool for name,obj in raw if name == 'thread.run.step.completed'
                          for tool in obj['step_details'].get('tool_calls',[])]
                require(len(closed) == 1 and closed[0]['id'] == call['id'] and
                        closed[0]['function']['output'] == expected, 'completed step lost the original tool output')
        streams.append(dict(method='POST', path=ROUTES[phase], sdk=sdk, trace=trace_ids[slot],
                            terminal=terminal, events=len(raw), thread=tid, run=typed['run']['id']))
    return streams


def read_packets(directory):
    directory = Path(directory)
    return [((directory/f'{i}.request').read_bytes(), (directory/f'{i}.wire').read_bytes())
            for i in range(1,6)]
