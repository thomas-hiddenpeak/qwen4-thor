"""Replay real SDK request bytes and ordinal. Keep credentials in the TLS driver."""
from pathlib import Path
import json,os,subprocess,select
w=Path(__file__).resolve().parent
def exchange(sdk,body,send):
    data=json.loads((w/'paths.json').read_bytes())
    binary=data['sdks'][sdk]
    cmd=[binary,'-IB',w/'sdk.py'] if sdk.startswith('python-') else [data['node'],w/'sdk.mjs',binary]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,
                          env={k:v for k,v in os.environ.items() if k in ('HOME','LANG','PATH','TZ')}) as child:
        try:
            def emit(row):
                child.stdin.write(json.dumps(row)+'\n')
                child.stdin.flush()
            def read():
                assert select.select([child.stdout],[],[],16)[0],sdk
                return json.loads(child.stdout.readline())
            emit(body)
            for index in ('0','1'):
                wire=read()
                assert wire['retry']==index and json.loads(wire['body'])==body
                assert wire['key']=='receipt-'+sdk.split('-')[0]
                reply=send(index,wire['body'],wire['path'],wire['key'])
                emit(dict(lost=True) if index=='0' else reply)
            done=read()
            assert done['id'].startswith('resp_') and done==dict(sdk=sdk,status='completed',text='42',id=done['id'],attempts=['0','1']),done
            child.stdin.close()
            assert child.wait(6)==0 and not child.stdout.read()
            return done
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(3)
if __name__=='__main__':
    def local(index,body,path,key):
        print(index,path,key,flush=True)
        obj=dict(id='resp_mock',object='response',status='completed',output=[dict(type='message',role='assistant',content=[dict(type='output_text',text='42',annotations=[])])])
        if json.loads(body).get('stream'):
            events=[dict(type='response.created',response=obj),dict(type='response.output_text.delta',delta='42'),dict(type='response.completed',response=obj)]
            raw=''.join('event: '+e['type']+'\ndata: '+json.dumps(e)+'\n\n' for e in events)
            return dict(status=200,headers={'content-type':'text/event-stream'},body=raw)
        return dict(status=200,headers={'content-type':'application/json'},body=json.dumps(obj))
    for name in ['python-3.55.1','node-7.47.0']:
        body=dict(model='fixture',input='question',temperature=0,
                  reasoning={'effort':'none'},max_output_tokens=32,stream=name.startswith('node'))
        if not body['stream']:body.update(background=True)
        print(exchange(name,body,local))
