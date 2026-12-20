"""Prompt restrictions and public tool catalogs from recorded project operations."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

BASE = runpy.run_path(str(Path(__file__).resolve().parents[1]/'serve-response-tool-defaults-20261221/cases.py'))


def fixtures():
    rows = {}

    def add(name, body, flow, invalid=False, *, index=-1, catalog=False):
        final = flow[-1]['response']
        calls = [x['call_id'] for x in final['output'] if x['type'] in ('function_call','custom_tool_call')]
        for route in (('stream','key-stream') if index >= 0 else
                      ('stream','suffix','get','key-stream','key-json','eof')):
            frames = deepcopy(flow)
            request = dict(body,stream=route!='key-json')
            if route == 'eof':
                request['background'] = True
                for event in frames:
                    if 'response' in event:
                        event['response']['background'] = True
            saved = json.dumps(frames[-1]['response'])
            cut = route == 'suffix'
            data = BASE['wire'](frames[2:] if cut else frames[:-1] if route == 'eof' else frames)
            for beta in (False,True):
                key = '/'.join((name,route,'beta' if beta else 'ordinary'))
                assert key not in rows
                rows[key] = dict(body=request,beta=beta,rid=final['id'],calls=calls,
                                 after=1 if cut else None,wire=data,saved=saved,
                                 last=len(flow)-1,mode=dict(suffix='stream',eof='lookup').get(route,route),
                                 invalid=invalid,index=index,catalog=catalog,route=route)

    for family,body,raw in BASE['samples']():
        events = [json.loads(s[6:]) for s in raw.splitlines() if s.startswith('data: {')]
        if family.endswith('/native'):
            target = body['tool_choice']
            bare = dict(target,name=events[-1]['response']['output'][0]['name'])
            namespaces = [tool['name'] for tool in body['tools']
                          if any(t['name']==bare['name'] for t in tool['tools'])]
            assert namespaces == (['project','catalog'] if family=='function/native' else ['project'])
            public = events[-1]['response']['tools']
            prompt = dict(id='pmpt_a',version='1')
            body = dict(body,prompt=prompt)
            del body['tool_choice']
            wrong = dict(target,name='other')
            for label,choice in [('exact',target), ('bare',bare), ('auto','auto'), ('none','none'),
                                 ('other',wrong), ('allowed',dict(type='allowed_tools',mode='auto',tools=[target])),
                                 ('excluded',dict(type='allowed_tools',mode='required',tools=[wrong]))]:
                flow = deepcopy(events)
                for event in flow:
                    if 'response' in event:
                        event['response'].update(prompt=prompt,tool_choice=choice)
                if label == 'exact':
                    hidden = dict(body,input=[dict(type='item_reference',id='msg_prior')])
                    add(family+'/reference',hidden,flow)
                add(family+'/'+label,body,flow,label in ('none','other','excluded') or
                    (label=='bare' and len(namespaces)>1))
            continue

        # Use just the recorded final structured message as a fresh answer.
        # A former program output has no place in an operation with no history.
        assert [x['type'] for x in events[-1]['response']['output']] == ['program_output','message']
        body = dict(body,input='Q')
        for key in ('previous_response_id','tools','tool_choice','parallel_tool_calls','max_tool_calls'):
            del body[key]
        base = events[:2]+events[4:]
        for i,event in enumerate(base):
            event['sequence_number'] = i
            if 'output_index' in event:
                assert event.pop('output_index') == 1
                event['output_index'] = 0
            if 'response' in event:
                event['response'].update(previous_response_id=None,tools=[],tool_choice='auto',
                                         parallel_tool_calls=True,max_tool_calls=None)
        del base[-1]['response']['output'][0]
        flow = deepcopy(base)
        for event in flow:
            if 'response' in event:
                event['response'].update(prompt=prompt,tools=public,tool_choice='required')
        add(family+'/required',dict(body,prompt=prompt),flow,True)
        extra = [dict(type='web_search')]
        for submitted in ('empty','absent'):
            sent = dict(body,tools=[]) if submitted=='empty' else body
            prefix = family+'/'+submitted+'/'
            add(prefix+'match',sent,base)
            for label,index in [('missing',-1),('null',-1),('extra',-1),('opening',0),('progress',1)]:
                if submitted=='empty' and label!='missing':
                    continue  # Existing explicit declarations have separate checks.
                flow = deepcopy(base)
                snapshot = flow[index]['response']
                if label=='missing':
                    del snapshot['tools']
                else:
                    snapshot['tools'] = None if label=='null' else extra
                add(prefix+label,sent,flow,True,index=index,catalog=True)
    return rows
