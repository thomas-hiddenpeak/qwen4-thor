"""Exercise captured Assistants streams, plus single-fault variants."""
from copy import deepcopy
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = HERE.parent/'serve-assistant-client-readers-20261213'
sys.path.insert(0,str(SOURCE))
import verify as original


def events(stream):
    for block in stream.replace('\r\n','\n').split('\n\n'):
        if block.startswith('event: thread.'):
            name,body=block.split('\n')
            yield dict(event=name[7:],data=json.loads(body[6:]))


def options(row):
    request=row['request']
    result={}
    if 'assistant_id' in request:
        result['assistant_id']=request['assistant_id']
    if row['operation']!='create':
        result['thread_id']=row['run']['thread_id']
    if row['operation']=='submit':
        result.update(run_id=row['run']['id'],tool_outputs=deepcopy(request['tool_outputs']))
    return result


def matrix(sdk):
    cases=original.source_cases(sdk)
    capture=original.archive(HERE.parent/'serve-assistant-search-citations-20261213/wire.json.gz')['after']
    sse=capture['stream'].split('\r\n\r\n',1)[1]
    frames=list(events(sse))
    run=frames[-1]['data']
    cases['file_search']=dict(operation='stream',sse=sse,run=run,
        request=dict(assistant_id=run['assistant_id'],stream=True),
        path='/v1/threads/'+run['thread_id']+'/runs',
        messages=[json.loads(capture['message'])],
        steps=[r['data']['id'] for r in frames if r['event']=='thread.run.step.created'])
    for row in cases.values():
        row['options']=options(row)
    def variant(name, source, edit):
        row=cases[name]=deepcopy(cases['tool_'+source])
        row.update(reject=True)
        parts=list(events(row['sse']))
        def one(kind):
            return next(v['data'] for v in parts if v['event']=='thread.'+kind)
        edit(one, row['options'])
        row['sse']=''.join('event: '+v['event']+'\r\ndata: '+json.dumps(v['data'])+'\r\n\r\n'
                            for v in parts)+'event: done\r\ndata: [DONE]\r\n\r\n'
    def calls(one):
        return one('run.requires_action')['required_action']['submit_tool_outputs']['tool_calls']
    def submitted(one):
        return one('run.step.completed')['step_details']['tool_calls'][0]
    variant('foreign_thread','create',lambda e,_:e('created').update(id='foreign'))
    variant('step_run','create',lambda e,_:e('run.step.created').update(run_id='foreign'))
    variant('step_assistant','create',lambda e,_:e('run.step.in_progress').update(assistant_id='foreign'))
    variant('step_thread','submit',lambda e,_:e('run.step.completed').update(thread_id='foreign'))
    variant('message_run','stream',lambda e,_:e('message.created').update(run_id='foreign'))
    variant('message_assistant','stream',lambda e,_:e('message.completed').update(assistant_id='foreign'))
    variant('message_step','stream',lambda e,_:e('run.step.completed')['step_details']['message_creation'].update(message_id='foreign'))
    variant('call_id','create',lambda e,_:calls(e)[0].update(id='other'))
    variant('call_name','create',lambda e,_:calls(e)[0]['function'].update(name='different'))
    variant('call_argument','create',lambda e,_:calls(e)[0]['function'].update(arguments='{"write":true}'))
    variant('duplicate_call','create',lambda e,_:calls(e).append(deepcopy(calls(e)[0])))
    variant('missing_call','create',lambda e,_:calls(e).clear())
    variant('output_id','submit',lambda e,_:submitted(e).update(id='other'))
    variant('output_text','submit',lambda e,_:submitted(e)['function'].update(output='another release'))
    variant('expected_run','submit',lambda _,o:o.update(run_id='other'))
    variant('expected_thread','stream',lambda _,o:o.update(thread_id='other'))
    variant('expected_assistant','create',lambda _,o:o.update(assistant_id='other'))
    return cases


def direct(candidate):
    sys.path.insert(0,str(ROOT))
    from tools.serve_responses.stream_client import read_assistant_messages
    rows={}
    for name,row in matrix(original.CLIENTS[0]).items():
        if not row.get('reject'):
            continue
        try:
            result=read_assistant_messages(events(row['sse']),**(row['options'] if candidate else {}))
        except ValueError as exc:
            rows[name]=str(exc)
        else:
            rows[name]=len(result)
    return rows


if __name__=='__main__':
    print(json.dumps(direct('--bound' in sys.argv),indent=2))
