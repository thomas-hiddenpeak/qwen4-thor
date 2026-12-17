"""Private Thor CPU fixture with production management, indexing and TLS. No model."""
import concurrent.futures
import contextlib
import hashlib
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import time

here = Path(__file__).resolve().parent
root = Path.cwd()
sys.path.insert(0,str(root))
from tools.serve_responses.test_files_transport import Stack, certificates, form

out = Path(sys.argv[2]).resolve()
assert (root/'build').resolve() in out.parents
out.mkdir(mode=0o700)
versions = json.loads(Path(sys.argv[1]).read_bytes())
cert = out/'cert'
certificates(cert)
stage = root/'docs/evidence/serve-combined-delivery-20261217/issued.json'
release = json.loads(stage.read_bytes())['publication']['publication_revision']
text = f'Project record: q4t registered release {release}.\n'
assert release==794
records = []
report = dict(text=text, records=records, clients={}, closed=False, status='PENDING')


def raw(label, method, path, expected=200, data=None, count=None, other=False):
    headers = {'Authorization':'Bearer '+(server.other_key if other else server.key)}
    if isinstance(data,bytes):
        headers['Content-Type'] = 'multipart/form-data; boundary=f'
        body = data
    elif data is not None:
        headers['Content-Type'] = 'application/json'
        body = json.dumps(data)
    else:
        body = None
    if count is not None:
        headers['X-Stainless-Retry-Count'] = str(count)
    conn = http.client.HTTPSConnection('127.0.0.1',server.port,context=server.context,timeout=6)
    try:
        conn.request(method,path,body,headers)
        response = conn.getresponse()
        item = dict(name=label, method=method, path=path, count=count, other=other,
                    body=data if not isinstance(data,bytes) else hashlib.sha256(data).hexdigest(),
                    status=response.status, stop=response.headers.get_all('X-Should-Retry', []),
                    wire=response.read().decode())
    finally:
        conn.close()
    records.append(item)
    print(label, response.status, flush=True)
    assert response.status==expected, item
    return json.loads(item['wire'])


def wait(label):
    for i in range(40):
        current = raw(label+'-'+str(i),'GET',member)
        if current['status']=='completed':
            return current
        assert current['status']=='in_progress'
        time.sleep(.1)
    raise RuntimeError('unsettled file')


def program(name):
    exe = versions['sdks'][name]
    cmd = ([exe,'-IB',here/'client.py'] if name.startswith('python-') else
           [versions['node'],here/'client.mjs',exe])
    settings = dict(cases=cases, url='https://127.0.0.1:'+str(server.port), ca=str(cert/'ca.pem'),
                    token=server.key, file=file, store=store, sdk=name)
    proc = subprocess.run(cmd,input=json.dumps(settings).encode(),capture_output=True,timeout=40,
                          env=dict(os.environ,NODE_EXTRA_CA_CERTS=settings['ca']))
    if proc.returncode:
        (out/(name+'.err')).write_bytes(proc.stderr)
        print('failed',name,flush=True)
        return name,None
    print('passed',name,flush=True)
    return name,json.loads(proc.stdout)


def case(path,body=None):
    return dict(method='POST' if body is not None else 'DELETE', path=path, body=body)


try:
    with contextlib.closing(Stack(out/'stack',cert,vector_fixture=True,json_limit=65536)) as server:
        payload = form(text.encode()).replace(b'x.bin',b'release.md').replace(
            b'application/octet-stream',b'text/markdown')
        file = raw('source','POST','/v1/files',data=payload)['id']
        stores = '/v1/vector_stores'
        store = raw('create','POST',stores,data={'name':'first'},count=0)['id']
        detail = stores+'/'+store
        files = detail+'/files'
        member = files+'/'+file
        first = dict(file_id=file,attributes={'stage':'old'})
        raw('attach','POST',files,data=first)
        assert wait('initial')['attributes']==first['attributes']
        assert raw('detach','DELETE',member)['deleted']
        raw('missing','GET',member,404)
        second = dict(file_id=file,attributes={'stage':'new'})
        raw('reattach','POST',files,data=second)
        current = wait('new')
        assert current['attributes']==second['attributes']
        assert raw('rename','POST',detail,data={'name':'current'})['name']=='current'
        cases = dict(create=case(stores,{'name':'first'}),rename=case(detail,{'name':'first'}),
                     attach=case(files,first), change=case(member,{'attributes':{'stage':'old'}}),
                     batch=case(detail+'/file_batches',{'file_ids':[file]}),
                     detach=case(member),erase=case(detail))
        report.update(file=file,store=store,cases=cases)
        lost = raw('delayed-delete','DELETE',member,409,count=1)
        assert lost['error']['code']=='stored_write_outcome_unknown' and records[-1]['stop']==['false']
        assert raw('survived','GET',member)==current
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            report['clients'] = dict(pool.map(program,sorted(versions['sdks'])))
        assert raw('check-file','GET',member)==current
        assert raw('check-store','GET',detail)['name']=='current'
        listing = raw('list','GET',stores)
        assert [s['id'] for s in listing['data']]==[store]
        raw('isolated','GET',member,404,other=True)
        answer = raw('search','POST',detail+'/search',count=1,
                     data={'query':'release','filters':{'type':'eq','key':'stage','value':'new'}})
        assert len(answer['data'])==1 and answer['data'][0]['file_id']==file
        assert [part['text'] for part in answer['data'][0]['content']]==[text]
        assert raw('fresh','POST',member,data={'attributes':{'stage':'fresh'}},
                   count=0)['attributes']=={'stage':'fresh'}
        assert raw('remove','DELETE',member,count=0)['deleted']
        raw('removed','GET',member,404)
        assert raw('erase','DELETE',detail)['deleted']
        raw('absent','GET',detail,404)
        assert raw('source-retained','GET','/v1/files/'+file)['id']==file
        assert raw('clean','DELETE','/v1/files/'+file)['deleted']
        assert all(report['clients'].values())
    report['status'] = 'PASS'
finally:
    if 'server' in globals():
        report['closed'] = (server.entry.poll() is not None and server.backend.poll() is not None
                            and not server.thread.is_alive() and server.error is None)
    (out/'report.json').write_text(json.dumps(report,indent=2))
assert report['closed']
