"""Reuse a recorded project lookup with two creation sources and known tools."""
from copy import deepcopy
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORIGIN = HERE.parent/'serve-responses-business-20261109/business-01'


def cases():
    request = json.loads((ORIGIN/'tool.request.json').read_bytes())['request']
    frames = [json.loads(x[6:]) for x in (ORIGIN/'tool.wire').read_bytes().splitlines()
              if x.startswith(b'data: ')]
    assert [x['sequence_number'] for x in frames] == list(range(30))
    terminal = frames[-1]['response']
    assert terminal['output'][0]['name']=='read_project_record' and 'tool_choice' not in terminal
    caps = {'responses':{'creation_receipt':dict(header='Idempotency-Key', requires_store=True,
        lookup_field='q4t_replay_only',lookup_value=True,recovery='retrieve_original_resource_or_stream',
        missing_receipt='stored_write_outcome_unknown')}}
    rules = ('declared','inherited','absent','catalog','prompt','previous','conversation','choice','parallel',
             'limit','store','background','metadata','nullable')
    for rule in (*rules, 'input-declared', 'input-store', 'input-background', 'input-metadata', 'input-limit',
                 'input-nullable'):
        body = deepcopy(request)
        check = rule.removeprefix('input-')
        if rule == check:
            body['instructions'] = body.pop('input')
        if check == 'nullable':
            body.update(store=None, background=None, metadata=None, max_tool_calls=None)
        rows = deepcopy(frames)
        for row in rows:
            resource = row.get('response')
            if resource is not None:
                resource.update(instructions=body.get('instructions'),tool_choice=body['tool_choice'])
        saved = rows[-1]['response']
        history = None
        if rule in ('inherited','absent','catalog'):
            tools = body.pop('tools')
            del body['parallel_tool_calls'],body['tool_choice']
            if rule == 'inherited':
                body['previous_response_id'] = 'resp_parent'
                history = dict(inherited=dict(previous_response_id='resp_parent',
                    items=[dict(type='additional_tools',tools=tools)]))
            for row in rows:
                if 'response' in row:
                    row['response'].update(tool_choice='auto',parallel_tool_calls=True,
                        tools=terminal['tools'] if rule=='catalog' else [],
                        previous_response_id=body.get('previous_response_id'))
        elif check not in ('declared','nullable'):
            patch = dict(prompt=dict(prompt=dict(id='pmpt_other',version='1')),
                previous=dict(previous_response_id='resp_other'),conversation=dict(conversation=dict(id='conv_other')),
                choice=dict(tool_choice='auto'),parallel=dict(parallel_tool_calls=True),limit=dict(max_tool_calls=2))
            patch.update(store=dict(store=False),background=dict(background=True),metadata=dict(metadata={'actor':'x'}))
            saved.update(patch[check])
        for mode in ('get','resume','replay','keyed','keyed-json','direct','calls','live','lookup'):
            if mode in ('direct','calls','live'):
                routes = ['local']
            else:
                routes = ['ordinary','beta']
            flow = rows[:4] if mode=='lookup' else rows
            wire = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in flow)
            for route in routes:
                source = deepcopy(body)
                if mode=='keyed-json':
                    del source['stream_options'], source['stream']
                yield '/'.join((rule,mode,route)), dict(body=source,id=saved['id'],mode=mode,wire=wire,
                    beta=route=='beta',valid=check in ('declared','inherited','nullable'),history=history,
                    saved=json.dumps(saved),capabilities=caps)
