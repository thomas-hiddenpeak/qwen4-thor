"""The reader still fingerprints JSON-compatible SDK request options."""
from hashlib import sha256
import json

def samples():
    node = dict(type='object', required=['value'], additionalProperties=False,
                properties={'value':dict(enum=[0.1,1,9007199254740993])})
    decl = dict(type='function', name='lookup', strict=True, parameters=node)
    for name,token in [('tenth','0.10'), ('one','1.0'), ('large','9007199254740993'),
                       ('inexact','0.10000000000000001'), ('boolean','true'),
                       ('neighbor','9007199254740992')]:
        text = '{"value":'+token+'}'
        call = dict(type='function_call',id='fc_a',call_id='call_a',name='lookup',
                    arguments=text,status='completed')
        answer = dict(object='response',id='resp_a',status='completed',output=[call])
        events = [
            dict(type='response.created',response=dict(id=answer['id'])),
            dict(type='response.output_item.added',output_index=0,
                 item=dict(call,status='in_progress',arguments='')),
            dict(type='response.function_call_arguments.delta',item_id=call['id'],output_index=0,delta=text),
            dict(type='response.function_call_arguments.done',item_id=call['id'],output_index=0,arguments=text),
            dict(type='response.output_item.done',output_index=0,item=call),
            dict(type='response.completed',response=answer)]
        wire=''.join('data: '+json.dumps(dict(event,sequence_number=i))+'\n\n'
                     for i,event in enumerate(events))
        yield dict(name=name,request=dict(input='read',tools=[decl]),raw=json.dumps(answer),
                   wire=wire,id=answer['id'])

def payload():
    return json.dumps(list(samples())).encode()
