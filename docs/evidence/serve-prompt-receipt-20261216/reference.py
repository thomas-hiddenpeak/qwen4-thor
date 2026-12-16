import json
from pathlib import Path
import subprocess
HERE = Path(__file__).resolve().parent


def requests(api, key, typed, other):
    def row(**fields):
        return dict(type='realtime',**fields) if api=='realtime' else dict(input='local',**fields)
    valid = dict(id=key,version='1')
    for case, data in [('default',dict(id=key)), ('explicit',valid), ('null-version',dict(valid,version=None)),
                       ('null-variables',dict(valid,variables=None)), ('empty-map',dict(valid,variables={})),
                       ('id-empty',dict(id='')),('id-newline',dict(id=key+'\n')), ('id-spaces',dict(id='ab c')),
                       ('id-long',dict(id='x'*129)),('id-nonascii',dict(id='你好')),
                       ('unknown',dict(valid,extra=1)),('no-id',dict(version='1'))]:
        yield case,row(prompt=data)
    for i,version in enumerate(['', '1\n',' 1','01','-1','1.0','0','1234567890',False,1]):
        yield f'bad-version-{i}',row(prompt=dict(id=key,version=version))
    for i,name in enumerate(['','a\n','a b','x{','x}','x\x7f','测'*22,'x'*65]):
        yield f'key-{i}',row(prompt=dict(valid,variables={name:'x'}))
    yield 'count',row(prompt=dict(valid,variables={f'x{i}':'x' for i in range(65)}))
    yield 'typed',row(prompt=dict(id=typed,variables={'x':dict(type='input_text',text='{{ x }}')}))
    yield 'lookup.missing-variable',row(prompt=dict(id=typed,variables={}))
    yield 'lookup.wrong-variable',row(prompt=dict(id=typed,variables={'x':'text'}))
    yield 'lookup.other-api',row(prompt=dict(id=other))
    yield 'lookup.tenant',row(prompt=valid)
    yield 'lookup.missing-version',row(prompt=dict(valid,version='999999999'))
    yield 'lookup.unknown-id',row(prompt=dict(id='x'*128))
    yield 'inherit',row()
    yield 'clear',row(prompt=None)


if __name__=='__main__':
    if HERE.parent.name != 'build':
        raise SystemExit('Run a copy with the binding probe in a new build subdirectory.')
    with (HERE/'reference.jsonl').open('x') as f, subprocess.Popen(
            [HERE/'binding',HERE/'registry'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as app:
        def send(action,name,body):
            row=dict(action=action,case=name,body=body)
            if name=='lookup.tenant':row['scope']='client:other'
            app.stdin.write(json.dumps(row)+'\n')
            app.stdin.flush()
            v=json.loads(app.stdout.readline())
            print(json.dumps([row,v],ensure_ascii=False),file=f,flush=True)
            return v
        keys={}
        for api in ('responses','realtime'):
            for flag in (False,True):
                d=dict(api=api,variables={'x':'input_text'} if flag else {},
                       request=dict(instructions='Answer {{x}}' if flag else 'Answer briefly.'))
                keys[api,flag]=send('register',api+str(flag),d)['active']['id']
        for api,other in [('responses','realtime'),('realtime','responses')]:
            for label,body in requests(api,keys[api,False],keys[api,True],keys[other,False]):
                send(api,label,body)
        app.stdin.close()
        assert app.wait(timeout=8)==0
