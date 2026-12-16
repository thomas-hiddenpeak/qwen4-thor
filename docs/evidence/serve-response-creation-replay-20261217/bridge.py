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
                reply=send(index,wire['body'],wire['path'])
                emit(dict(lost=True) if index=='0' else reply)
            done=read()
            assert done==dict(sdk=sdk,status=409,code='response_creation_outcome_unknown',attempts=['0','1']),done
            child.stdin.close()
            assert child.wait(6)==0 and not child.stdout.read()
            return done
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(3)
if __name__=='__main__':
    def local(index,body,path):
        print(index,path,flush=True)
        return dict(status=409,headers={'content-type':'application/json','x-should-retry':'false'},
                    body=json.dumps(dict(error=dict(message='Unknown',code='response_creation_outcome_unknown',param='store'))))
    for name in ['python-3.55.1','node-7.47.0']:
        body=dict(model='fixture',input='question',temperature=0,
                  reasoning={'effort':'none'},max_output_tokens=32,stream=name.startswith('node'))
        if not body['stream']:body.update(background=True)
        print(exchange(name,body,local))
