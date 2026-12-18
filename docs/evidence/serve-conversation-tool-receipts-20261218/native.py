"""Exercise real append and replay against the native private object-store fixture."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
root = HERE.parents[2]
base = '/v1/conversations'
direct = dict(type='direct')
program = dict(type='program', caller_id='owner')
call = dict(type='function_call',call_id='one',name='read',arguments='{"k":1}',namespace='project')
out = dict(type='function_call_output',call_id='one',output='794')
custom = dict(type='custom_tool_call',call_id='two',name='search',input='position')
answer = dict(type='custom_tool_call_output',call_id='two',output='main')
approval = dict(type='mcp_approval_request',name='read',arguments='{}',server_label='private')
decision = dict(type='mcp_approval_response',approval_request_id='ask',approve=False,reason='not needed')


def probe_rows():
    named = dict(out,name='read',namespace='project')
    other = dict(call,call_id='other')
    child = dict(call,caller=program,**{'async':True})
    child_result = dict(out,caller=program)
    yield 'paired',[call,named,custom,answer]
    yield 'reverse',[out,call,answer,custom]
    yield 'fragment',[out,answer]
    yield 'duplicate-fragment',[out,out]
    yield 'custom-program',[dict(custom,caller=program), dict(answer,caller=program)]
    yield 'program',[child,child_result]
    yield 'program-other',[child,dict(child_result,caller=dict(program,caller_id='sibling'))]
    yield 'program-direct',[child,dict(out,caller=direct)]
    yield 'unbound-name',[child,dict(child_result,name='other')]
    yield 'child-duplicated',[child,child_result,child_result]
    yield 'direct',[dict(call,caller=direct),dict(out,caller=None)]
    yield 'wrong-name',[call,dict(named,name='other')]
    yield 'wrong-space',[call,dict(named,namespace='other')]
    yield 'wrong-owner',[call,child_result]
    yield 'wrong-kind',[call,dict(answer,call_id='one')]
    yield 'wrong-custom',[custom,dict(out,call_id='two')]
    yield 'ambiguous',[call,dict(call,name='other'),out]
    yield 'unanswered-duplicate',[call,dict(call,name='other')]
    yield 'double-result',[call,out,out]
    yield 'different-ids',[call,other,dict(named,call_id='other'),out]
    yield 'custom',[dict(custom,namespace='catalog',**{'async':True}),dict(answer,output=[dict(type='input_text',text='a')])]
    yield 'incomplete',[dict(call,status='incomplete',arguments='{"half":'),dict(out,status='in_progress')]
    yield 'empty',[dict(call,arguments='',name='',call_id=''),dict(out,call_id='')]
    yield 'empty-parent',[dict(child,caller=dict(program,caller_id=''))]
    yield 'opaque',[dict(call,arguments='bad args',name='raw<tool>',call_id='中文'+('a'*256))]
    yield 'nullable',[dict(call,caller=None,**{'async':False}),dict(out,name=None,namespace=None)]
    yield 'approval',[dict(approval,id='ask'),decision]
    yield 'decision',[decision]
    yield 'mcp-label',[dict(approval,server_label='')]
    yield 'mcp-bad-id',[dict(decision,request_id='other')]
    yield 'mcp-bad-approve',[dict(decision,approve=0)]
    yield 'bad-caller',[dict(call,caller=dict(type='program'))]
    yield 'bad-flag',[dict(call,**{'async':1})]
    yield 'wrong-payload',[dict(call,arguments={})]
    yield 'name-null',[dict(call,name=None)]
    yield 'bad-result-id',[dict(out,call_id=42)]


def drive(work,folder):
    assert hashlib.sha256((work/'probe').read_bytes()).hexdigest()==json.loads((HERE/'probe.json').read_bytes())['binary']
    stream=(work/(folder+'.jsonl')).open('x')
    with subprocess.Popen([work/'probe',work/folder],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          text=True) as proc:
        def post(label,target=base,body=None,key='',scope='client:local'):
            request=dict(scope=scope,method='POST',target=target,body=body or {},key=key)
            print(json.dumps(dict(request,body=json.dumps(request['body'],separators=(',',':')))),
                  file=proc.stdin,flush=True)
            status,code,data=proc.stdout.readline().rstrip().split(' ',2)
            result=dict(status=int(status),code=code,reply=json.loads(data))
            stream.write(json.dumps(dict(label=label,**request,**result),ensure_ascii=False)+'\n')
            stream.flush()
            if result['status']!=200:
                print(label,status,code,str(result['reply'])[:95])
            return result
        def target(name,history=()):
            row=post(name+'/create',body=dict(items=list(history)) if history else None)
            assert row['status']==200
            return base+'/'+row['reply']['id']+'/items'
        def replay(name,items,history=(),foreign=False):
            path=target(name,history)
            initial=dict(items=items)
            key='append-'+name
            first=post(name+'/original',path,initial,key)
            if first['status']==200:
                lookup=dict(initial,q4t_replay_only=True)
                again=post(name+'/replay',path,lookup,key)
                assert again==first
                if foreign:
                    other=post(name+'/foreign',path,lookup,key,'client:other')
                    assert other['status'] in (404,409)
            return first
        for name,items in probe_rows():
            result=replay(name,items)
            if result['status']!=200:
                continue
            refs=[dict(id=row['id'],type='item_reference') for row in result['reply']['data']]
            if name=='paired':
                del refs[0]['type']
                refs[1]['type']=None
            result=replay(name+'-refs',refs,foreign=name=='paired')
            assert result['status']==200,(name,result['code'])
        refs=post('seed',target('seed'),dict(items=[call,out]))
        row,old=refs['reply']['data']
        implicit=dict(type='function_call_output',output='42')
        replay('mixed',[dict(id=row['id']),implicit])
        replay('historic',[implicit],history=[call])
        replay('stored-output',[dict(old,type='function_call_output',call_id=None)])
        replay('historic-selector',[dict(call,call_id='new',name='other'),
                                    dict(implicit,name='read',namespace='project')],history=[call])
        proc.stdin.close()
        assert proc.wait(timeout=8)==0
    stream.close()


if __name__=='__main__':
    drive(Path(sys.argv[1]),sys.argv[2])
