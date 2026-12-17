"""Verify late writes, interrupted streams and the earlier private tenant state."""
from contextlib import closing
import http.client
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
root = Path.cwd()
sys.path.insert(0,str(root))
from tools.serve_responses.test_files_transport import Stack, certificates, form

prev, out = (Path(k).resolve() for k in sys.argv[1:])
assert all((root/'build').resolve() in f.parents for f in (prev,out))
out.mkdir(mode=0o700)
cert = out/'cert'
certificates(cert)
data = json.loads((prev/'report.json').read_bytes())
seed = data['inputs']['python-2.33.0']
records = []
report = dict(status='PENDING', records=records, closed=False)


def raw(name,method,path,expected=200,*,other=False,value=None,count=None,key=None,paused=False):
    headers = {'Authorization':'Bearer '+(server.other_key if other else server.key)}
    if count is not None:
        headers['X-Stainless-Retry-Count']=str(count)
    if key:
        headers['Idempotency-Key']=key
    if paused:
        assert not other and method=='POST' and count==1
        start = server.head().replace(b'/v1/files',path.encode())
        start = start[:-2]+b'X-Stainless-Retry-Count: 1\r\n\r\n'
        with server.socket() as sock:
            sock.sendall(start+b'1000\r\n'+b'x'*4096+b'\r\n')
            r = http.client.HTTPResponse(sock)
            r.begin()
            status, wire, stop = r.status,r.read(),r.headers.get_all('x-should-retry',[])
            r.close()
    else:
        body = value
        if isinstance(value,dict):
            headers['Content-Type']='application/json'
            body=json.dumps(value)
        if isinstance(value,bytes):
            headers['Content-Type']='multipart/form-data; boundary=f'
        c=http.client.HTTPSConnection('127.0.0.1',server.port,context=server.context,timeout=7)
        try:
            c.request(method,path,body,headers)
            r=c.getresponse()
            status, wire, stop = r.status,r.read(),r.headers.get_all('x-should-retry',[])
        finally:
            c.close()
    entry=dict(label=name,method=method,path=path,other=other,paused=paused,status=status,count=count,
               key=key,stop=stop,wire=wire.decode())
    records.append(entry)
    print(name,status,flush=True)
    assert status==expected,entry
    result=json.loads(wire)
    if expected==409:
        assert result['error']['code']=='stored_write_outcome_unknown' and stop==['false']
    return result


try:
    with closing(Stack(out/'stack',cert,json_limit=65536,history_objects=prev/'stack/objects')) as server:
        for path in ('/v1/skills','/v1/containers'):
            assert raw('no-orphans','GET',path)['data']==[]
        remaining = raw('retained','GET','/v1/files')
        assert {v['id'] for v in remaining['data']}=={v['file'] for v in seed.values()}
        for source in seed.values():
            path='/v1/files/'+source['file']
            raw('late-file','DELETE',path,409,count=1)
            assert raw('intact','GET',path)['id']==source['file']
            raw('isolated','GET',path,404,other=True)
            assert raw('intentional','DELETE',path,count=0)['deleted']
        raw('paused-skill','POST','/v1/skills',409,count=1,paused=True)
        first, second = seed['sync']['archives']
        item=raw('create','POST','/v1/skills',value={'files':first},count=0)
        path='/v1/skills/'+item['id']
        raw('paused-version','POST',path+'/versions',409,count=1,paused=True)
        version=raw('new-version','POST',path+'/versions',value={'files':second,'default':True})
        assert version['version']=='2'
        raw('late-default','POST',path,409,value={'default_version':'1'},count=1)
        raw('late-removal','DELETE',path,409,count=1)
        current=raw('survived','GET',path)
        assert current['latest_version']==current['default_version']=='2'
        raw('skill-isolated','GET',path,404,other=True)
        assert raw('remove-skill','DELETE',path)['deleted']
        container=raw('workspace','POST','/v1/containers',value={'name':'release-check'})
        path='/v1/containers/'+container['id']
        raw('paused-copy','POST',path+'/files',409,count=1,paused=True)
        assert raw('no-copy','GET',path+'/files')['data']==[]
        assert raw('close','DELETE',path)['deleted']
        for name,count in [('create-file',0),('replay-file',1)]:
            response=raw(name,'POST','/v1/files',value=form(b'project rev794'),count=count,key='q4t-fixture')
            if not count:
                initial=response
            else:
                assert response==initial
        assert raw('clean-file','DELETE','/v1/files/'+initial['id'])['deleted']
        for path in ('/v1/skills','/v1/containers','/v1/files'):
            assert raw('empty','GET',path)['data']==[]
        report['status']='PASS'
finally:
    if 'server' in globals():
        report['closed']=(server.entry.poll() is not None and server.backend.poll() is not None
                          and not server.thread.is_alive() and server.error is None)
    (out/'report.json').write_text(json.dumps(report,indent=2))
assert report['closed']
