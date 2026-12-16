"""Direct TLS request loss and private project tool receipts on the native service."""
from contextlib import closing
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import ssl
import time

MIB=1024**2



def run(port,ca,keys,model,out,get,proc,ingress,leaf,limitfd):
    result=dict(model_pid=proc.pid,ingress_pid=ingress.pid,observations=[])
    context=ssl.create_default_context(cafile=ca)
    def record():
        (out/'business.json').write_text(json.dumps(result,indent=2)+'\n')
    def memory(key):return int((leaf/('memory.'+key)).read_text())
    def counters():
        return {k:int(v) for k,v in (s.split() for s in (leaf/'memory.events').read_text().splitlines())}
    def check():
        assert proc.poll() is None and get('/readyz')[0]==200
        assert Path('/proc',str(proc.pid),'cgroup').read_text().strip()=='0::/'+str(leaf.relative_to('/sys/fs/cgroup'))
    def watch(label):
        check()
        assert ingress.poll() is None
        status,buf=get('/metrics')
        assert status==200
        def metric(key):
            m=re.search(rb'^q4t_'+key.encode()+rb' ([0-9.eE+-]+)$',buf,re.M)
            assert m,key
            return int(float(m[1]))
        assert b'Reserved application body bytes (192 MiB cap).' in buf
        assert b'Shared reservations for large application bodies, JSON parsing' in buf
        current=memory('current')
        assert memory('max')==24576*MIB
        row=dict(label=label,ready=200,current=current,hard=memory('max'),limit=memory('high'),headroom=memory('high')-current,
                 events=counters(),optional=metric('optional_memory_reserved_bytes'),body=metric('request_body_bytes'),
                 prompt=metric('prompt_tokens_total'),generated=metric('generation_tokens_total'),started=metric('structured_workers_started_total'),
                 reaped=metric('structured_workers_reaped_total'),
                 active=metric('structured_workers_active'),
                 refused=metric('structured_resource_exhausted_total'))
        status,cfg=get('/v1/config')
        assert status==200
        row['jobs']=json.loads(cfg)['responses_background']
        row['objects']=json.loads(cfg)['application_state_health']
        result['observations'].append(row)
        record()
        return row
    initial=memory('high')
    assert initial==20480*MIB
    events=counters()
    result['requests']=[]
    result.update(mode=out.parent.name,wire={})
    def request(name,path,raw=None,retry=None,tenant='alpha',stored=None,method=None):
        assert len(result['requests'])<29 and name not in result['wire']
        method=method or ('GET' if raw is None else 'POST')
        headers={'authorization':'Bearer '+keys[tenant], 'content-type':'application/json'}
        if stored is not None:
            headers['idempotency-key']=stored
        if retry is not None:
            assert retry in ('0','1','2')
            headers['x-stainless-retry-count']=retry
        time.sleep(.055)
        with closing(HTTPSConnection('127.0.0.1',port,timeout=50,context=context)) as c:
            c.request(method,path,raw.encode() if raw is not None else None,headers)
            resp=c.getresponse()
            data=resp.read(1<<20).decode()
            h={k.lower():v for k,v in resp.getheaders() if k.lower() in
               ('content-type','x-should-retry','retry-after','x-request-id')}
            event=dict(name=name,path=path,method=method,tenant=tenant,retry=retry,
                       status=resp.status,headers=h,body=raw,stored=stored)
            result['requests'].append(event)
            result['wire'][name]=data
            record()
            return dict(status=resp.status,headers=h,body=data)
    def ask(name,path,body=None,status=200,**kw):
        r=request(name,path,json.dumps(body) if body is not None else None,**kw)
        assert r['status']==status,(name,r['status'],r['body'][:200])
        return json.loads(r['body'])
    from concurrent.futures import ThreadPoolExecutor
    from hashlib import sha256
    from processes import app, root, modes, sdk_request
    result.update(answers={}, sdk={}, ids={}, applications={})
    directory = out / 'operation'
    public = 'docs/evidence/serve-storage-guard-release-20261216/issued.json'
    pinned = 'be7e45cd3dbf0e3a4283d247138621eb343b0a192fb09efd8738a904c7b11fc0'
    url = 'https://127.0.0.1:' + str(port) + '/v1'
    scope = url + ' | alpha | ' + sha256(Path(ca).read_bytes()).hexdigest()

    def application(name, **args):
        row = app(directory, scope, **args)
        result['applications'][name] = row
        record()
        return row

    def idle(label):
        for i in range(130):
            row = watch(label + '-' + str(i))
            if (not any(row['jobs'][k] for k in ('owned', 'queued', 'running',
                    'uncertain', 'input_bytes', 'input_reserved_bytes'))
                    and not row['body'] and row['optional'] == first['optional']
                    and not row['active'] and row['started'] == row['reaped']):
                assert row['limit'] == initial and row['events'] == events
                return row
            time.sleep(.22)
        raise AssertionError(row)

    def unchanged(a, b):
        assert all(a[k] == b[k] for k in ('prompt','generated','optional','body',
                                         'started','reaped','refused','events'))

    def sdk(label, name, mode, operation):
        reply = sdk_request(name, mode, dict(operation, url=url, ca=str(ca),
                                             token=keys['alpha'], caps=cap))
        assert reply['transport'] == 'tls' and reply['request_id']
        return dict(name=label+'-'+name+'-'+mode, tenant='alpha', **reply)

    def log(row):
        assert len(result['requests']) < 29
        result['requests'].append({k:v for k,v in row.items() if k not in ('resource','selected')})
        result['sdk'][row['name']] = row
        record()

    def text(obj):
        return ''.join(part['text'] for item in obj['output'] if item['type']=='message'
                       for part in item['content'] if part['type']=='output_text').strip()

    def round_trip(label, creation, sender, prior):
        sent = sdk(label, sender, 'abandon', creation)
        log(sent)
        assert sent['closed_unread'] and 'resource' not in sent
        original = idle(label+'-original')
        assert original['generated'] > prior['generated']
        if label == 'call':
            operation = application('reopen')['request']
        else:
            cached = application('resume-answer',resource=selected)
            assert cached['executed'] is False and cached['reads'] == []
            operation = cached['request']
        assert operation == creation
        pair = ('node-7.47.0','node') if label == 'call' else ('python-3.55.1','async')
        primary = sdk(label, *pair, operation)
        log(primary)
        resource = primary['resource']
        assert resource['status'] == 'completed' and resource['usage']['output_tokens'] > 0
        assert resource['usage']['output_tokens'] == original['generated'] - prior['generated']
        assert resource['metadata'] == creation['body']['metadata']
        result['ids'][label] = rid = resource['id']
        others = [item for item in modes if item != pair]
        with ThreadPoolExecutor(2) as pool:
            for reply in pool.map(lambda pair: sdk(label, *pair, operation),others):
                log(reply)
                other = reply['resource']
                assert other['id'] == rid and other['status'] == 'completed'
                assert other['usage']['output_tokens'] == resource['usage']['output_tokens']
                assert reply['selected'] == primary['selected'] and text(other) == text(resource)
        canonical = ask(label+'-detail',path+'/'+rid)
        assert canonical['id'] == rid and canonical['status'] == 'completed'
        assert canonical['output'] == resource['output'] and text(canonical) == text(resource)
        assert canonical['metadata'] == operation['body']['metadata']
        result['answers'][label] = text(resource) if label == 'answer' else primary['selected']
        final = idle(label+'-recovered')
        unchanged(original, final)
        return resource, final

    def denied(name, operation, tenant='alpha', change=False, missing=False):
        body = dict(operation['body'], q4t_replay_only=True)
        if change:
            body['input'] = 'Changed question'
        reply = request(name,path,json.dumps(body),tenant=tenant,
                        stored='absent' if missing else operation['key'])
        code = 'idempotency_key_conflict' if change else 'stored_write_outcome_unknown'
        assert reply['status'] == 409 and json.loads(reply['body'])['error']['code'] == code
        assert reply['headers']['x-should-retry'] == 'false' and 'retry-after' not in reply['headers']

    try:
        first = watch('baseline')
        path = '/v1/responses'
        caps = ask('capabilities','/v1/capabilities')
        receipt = caps['responses']['creation_receipt']
        assert receipt['lookup_field']=='q4t_replay_only' and receipt['retention_seconds']==86400
        cap = dict(responses=dict(creation_receipt=receipt))
        initial_request = application('begin',model=model,record=public,sha256=pinned)['request']
        selected, prior = round_trip('call',initial_request,'python-3.55.1',first)
        follow = application('dispatch',resource=selected)
        assert follow['executed'] and len(follow['reads']) == 1
        final, prior = round_trip('answer',follow['request'],'node-7.47.0',prior)
        assert final['previous_response_id'] == selected['id'] != final['id']
        assert text(final) == str(follow['proof']['publication_revision'])
        assert follow['proof']['sha256'] == pinned
        denied('other-client',initial_request,tenant='beta')
        denied('missing',follow['request'],missing=True)
        denied('change',initial_request,change=True)
        ask('foreign',path+'/'+final['id'],status=404,tenant='beta')
        unchanged(prior,idle('complete'))
        assert len(result['requests']) == 29
        assert len({v['pid'] for v in result['sdk'].values()}) == 22
        assert len({v['pid'] for v in result['applications'].values()}) == 4
        assert sum(len(v['reads']) for v in result['applications'].values()) == 1
        assert not any(k in json.dumps(result) for k in keys.values())
        result['status'] = 'PASS'
    finally:
        record()
    return result
