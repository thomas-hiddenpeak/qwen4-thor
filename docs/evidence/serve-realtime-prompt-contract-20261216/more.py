import json,subprocess,sys
from pathlib import Path
b=Path(__file__).resolve().parent
def cases():
    def call(k='c',**fields):
        return dict(type='tool_search_call',arguments={},call_id=k,**fields)
    def result(k='c',**fields):
        return dict(type='tool_search_output',tools=[],call_id=k,**fields)
    for label,items in [('matched',[call(),result()]), ('bad-id',[call(),result('b')]),
                        ('missing',[call()]),('orphan',[result()]),('duplicate',[call(),result(),result()]),
                        ('again',[call(),result(),call(),result()]),('progress',[call(),result(status='in_progress')]),
                        ('follow',[call(),result(status='in_progress'),result()]),
                        ('incomplete',[call(),result(status='incomplete')]),
                        ('interleaved',[call(),call('d'),result('d'),result()]),
                        ('server',[call(None,execution='server'),result(None,execution='server')]),
                        ('server-id',[call('x',execution='server'),result(None,execution='server')]),
                        ('server-orphan',[result(None,execution='server')]),
                        ('server-missing',[call(None,execution='server')]),
                        ('wrong-mode',[call(),result(None,execution='server')]),
                        ('wide-id',[call('测'*86),result('测'*86)]),
                        ('zero',[call(''),result('')]),
                        ('first-null',[call(None),result(None)])]:
        yield 'history.'+label, dict(request=dict(input=items),variables={})
    for mode in ['realtime','responses']:
        for name,options in [('empty-auth',dict(authorization='')),('null-auth',dict(authorization=None)),
                             ('empty-headers',dict(headers={})),('null-headers',dict(headers=None))]:
            yield mode+'.'+name, dict(api=mode,variables={},request=dict(tools=[dict(type='mcp',server_label='docs',
                                                               server_url='https://example.test/mcp',**options)]))
        for count in [512,513]:
            yield mode+'.limit.'+str(count), dict(api=mode,variables={},request=dict(input=[dict(role='user',content='x')]*count))
        for label,value in [('none',None),('empty',[]),('plain','hello')]:
            yield mode+'.input.'+label, dict(api=mode,variables={},request=dict(input=value))
if __name__=='__main__':
    rows=[dict(kind='validate',path=k,value=v) for k,v in cases()]
    raw=''.join(json.dumps(row)+'\n' for row in rows)
    result=subprocess.check_output([b/'registry',b/'objects'],input=raw.encode(),timeout=15)
    with (b/'more.jsonl').open('x') as f:
        for row,v in zip(rows,map(json.loads,result.splitlines()),strict=True):
            print(json.dumps([row,v]),file=f)
            print(row['path'],v['ok'],v['message'][:54])
