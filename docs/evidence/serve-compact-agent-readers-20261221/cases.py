"""Held agent calls from the native projection plus independent client controls."""
import json


def cases(retained):
    raw = retained.read_text()
    original = json.loads(raw)
    user, call, steering, result, seal = original['output']
    assert call['type']=='multi_agent_call' and result['type']=='multi_agent_call_output'
    base = dict(code=200, path='compact', headers={}, request=dict(
        model='cpu-model', input=original['output'][:-1]))

    def item(key, inputs=None, ok=False, agent=True, beta=True, text=None):
        target = original if inputs is None else dict(original, output=[user, *inputs, seal])
        return dict(base, name=key, beta=beta, agent=agent, want='window' if ok else 'reject',
                    raw=text or (raw if inputs is None else json.dumps(target, ensure_ascii=False)))

    yield item('native', ok=True)
    wait_raw = retained.with_name('wait.json').read_text()
    wait = json.loads(wait_raw)
    for enabled in (True, False):
        row = item('wait' if enabled else 'wait-ordinary', ok=enabled, agent=enabled, text=wait_raw)
        row['request']=dict(model='cpu-model',input=wait['output'][:-1])
        yield row
    yield item('header-only', ok=True, beta=False)
    yield item('query-only', agent=False)
    yield item('standard', agent=False, beta=False)
    yield item('standard-user', [steering], True, False, False)
    for action in ('list_agents','spawn_agent','wait_agent','followup_task','interrupt_agent','send_message'):
        annotation=dict(type='file_citation',file_id='file_1',filename='a.txt',index=1)
        part=dict(type='output_text',text='🌱',annotations=[annotation])
        yield item(action, [dict(call, action=action,agent=None), steering,
                            dict(result,action=action,agent=dict(agent_name='root'), output=[part])], True)
    a = dict(call,id='ac_other',call_id='other')
    b = dict(result,id='ao_other',call_id='other')
    yield item('parallel',[call,a,steering,b,result],True)
    yield item('empty-output',[call, steering, dict(result,output=[])], True)
    yield item('no-annotations',[call, steering, dict(result,output=[dict(type='output_text',text='done')])], True)
    yield item('orphan',[result])
    yield item('inverted',[result,call])
    yield item('mismatch',[call,dict(result,action='wait_agent')])
    yield item('another-id',[call,b])
    yield item('repeat-result',[call,result,dict(result,id='other')])
    yield item('repeat-call',[call,result,dict(call,id='other'),dict(result,id='other2')])
    yield item('duplicate-id',[call,dict(result,id=call['id'])])
    yield item('ordinary-result',[call,dict(type='function_call_output',id='result',
                                          call_id='ac',output='done',status='completed')])
    yield item('duplicate-args',[dict(call,arguments='{"a":1,"a":2}'),result])
    yield item('bad-args',[dict(call,arguments='[]'),result])
    yield item('bad-action',[dict(call,action='offer'),dict(result,action='offer')])
    yield item('empty-call-id',[dict(call,call_id=''),dict(result,call_id='')])
    yield item('long-call-id',[dict(call,call_id='🟠'*65),dict(result,call_id='🟠'*65)])
    yield item('bad-agent',[dict(call,agent={'agent_name':'root','extra':True}),result])
    yield item('bad-owner',[call,dict(result,agent={'agent_name':3})])
    yield item('bad-status',[call,dict(result,status='completed')])
    yield item('bad-fields',[dict(call,unknown=True),result])
    yield item('agent-pending',[call,steering])
    for key,part in [
        ('scores',dict(type='output_text',text='a',logprobs=[])),
        ('wrong-type',dict(type='input_text',text='a')),
        ('null-refs',dict(type='output_text',text='a',annotations=None)),
        ('emoji-index',dict(type='output_text',text='🌱',annotations=[dict(annotation,index=2)])),
        ('unexpected-ref',dict(type='output_text',text='a',annotations=[dict(annotation,test=True)])),
        ('unsupported-ref',dict(type='output_text',text='a',annotations=[dict(type='file_path',file_id='f',index=0)]))
    ]:
        yield item(key,[call,dict(result,output=[part])])
    reply = dict(type='message',role='assistant',status='completed',id='msg_child',
                 agent={'agent_name':'root/worker'},content=[dict(type='output_text',text='794',annotations=[])])
    yield item('message',[reply],True)
    yield item('message-plain',[reply],agent=False)
    yield item('bad-role',[dict(reply,role='user')])
    yield item('bad-sender',[dict(reply,agent={'sender':'wrong'})])
    yield item('message-input',[dict(reply,content=[dict(type='input_text',text='794')])])
    yield item('bad-ref',[dict(reply,content=[dict(type='output_text',text='x',annotations=[dict(annotation,index=9)])])])
    yield item('user-owner',[dict(steering,agent={'agent_name':'root'})])
    yield item('duplicate-wire',text=raw.replace('"action":','"action":"list_agents","action":',1))
