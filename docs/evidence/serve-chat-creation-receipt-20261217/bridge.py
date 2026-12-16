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
            assert done['id'].startswith('chatcmpl-auto-') and done==dict(sdk=sdk,status='completed',text='42',id=done['id'],attempts=['0','1']),done
            child.stdin.close()
            assert child.wait(6)==0 and not child.stdout.read()
            return done
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(3)
