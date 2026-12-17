"""One bounded TLS run, including same ID and byte-identical input before any GET."""
from contextlib import closing
from http.client import HTTPSConnection
import hashlib
import io
import json
import re
import secrets
import ssl


def run(port, ca, keys, model, out, get, proc, ingress):
    from tools.examples.chat_client import read_json, read_sse
    from tools.examples.deadline_http import complete_body_length
    result = dict(model_pid=proc.pid, ingress_pid=ingress.pid, requests=[], answers={})
    context = ssl.create_default_context(cafile=ca)
    root = '/v1/chat/completions'
    cid = 'chatcmpl-creation-thor'
    item = root + '/' + cid
    key = {code:secrets.token_hex(24) for code in 'abc'}
    messages = [dict(role='system', content='Answer with a single number. Exercise A.'),
                dict(role='user', content='What is 17 + 25? Reply with just the number.')]
    request = dict(model=model, messages=messages, request_id=cid, cancel_token=secrets.token_hex(32),
                   temperature=0, seed=42, max_tokens=32, chat_template_kwargs={'enable_thinking':False},
                   store=True, stream=False)
    def record():
        (out/'business.json').write_text(json.dumps(result, indent=2)+'\n')
    def ask(name, path, data=None, *, status=200, tenant='alpha', delete=False,
            keyed=None, tag=None, error=None):
        assert proc.poll() is None and ingress.poll() is None and len(result['requests']) < 20
        headers = {'Authorization':'Bearer '+keys[tenant]}
        if keyed:
            headers['Idempotency-Key'] = key[keyed]
        body = None
        if data is not None:
            headers['Content-Type'] = 'application/json'
            body = json.dumps(data, separators=(',', ':')).encode()
            public = {k:v for k,v in data.items() if k!='cancel_token'}
            (out/(name+'.request')).write_text(json.dumps(public))
        method = 'DELETE' if delete else 'POST' if data is not None else 'GET'
        with closing(HTTPSConnection('127.0.0.1',port,timeout=65,context=context)) as conn:
            conn.request(method,path,body,headers)
            reply=conn.getresponse()
            raw=reply.read((1<<20)+1)
            (out/(name+'.wire')).write_bytes(raw)
            tags=reply.headers.get_all('X-Q4T-Chat-History',[])
            retry=reply.headers.get_all('X-Should-Retry',[])
            result['requests'].append(dict(name=name,tenant=tenant,method=method,path=path,
                status=reply.status,history=tags,retry=retry,keyed=keyed,
                request_digest=hashlib.sha256(body).hexdigest() if body else None,
                media=reply.headers.get_content_type(),length=reply.getheader('Content-Length'),
                transfer=reply.getheader('Transfer-Encoding'),bytes=len(raw)))
            record()
            assert reply.status==status,(name,reply.status,raw[:210])
            assert len(raw)<=1<<20 and complete_body_length(reply.headers,len(raw))
            if tag:
                assert len(tags)==1 and re.fullmatch('[0-9a-f]{32}',tags[0]),(name,tags)
                assert tag=='new' or tags==[tag],name
                assert tags[0].encode() not in raw
            else:
                assert not tags,name
            assert b'chatop_' not in raw
            if path==root and status==200:
                stream=data['stream']
                assert reply.headers.get_content_type()==('text/event-stream' if stream else 'application/json')
                if stream:
                    assert raw.count(b'data: [DONE]')==1
                parsed=(read_sse if stream else read_json)(io.BytesIO(raw))
                assert parsed.id==cid and parsed.model==model and parsed.usage['completion_tokens']>0
                choices=getattr(parsed,'choices',None)
                values=choices or [vars(parsed)]
                assert len(values)==data.get('n',1)
                assert all(v['finish_reason']=='stop' for v in values)
                result['answers'][name]=[v['message']['content'].strip() for v in values]
                record()
                return tags[0] if tags else None
            value=json.loads(raw)
            if error:
                assert value['error']['code']==error,(name,value)
                if status==409:assert retry==['false']
            return value
    def url(tag):
        return item+'?q4t_history_id='+tag
    def verify(name,tag,count=1):
        stored=ask('detail-'+name,url(tag),tag=tag)
        assert stored['id']==cid and len(stored['choices'])==count
        assert [q['message']['content'].strip() for q in stored['choices']]==result['answers']['create-'+name]
    def erase(name,tag):
        assert ask('erase-'+name,url(tag),delete=True)['deleted']

    caps=ask('capabilities','/v1/capabilities')
    history=caps['stored_chat']['history']
    assert history['create'] and history['keyed_replay'] and not history['sse_header_confirms_commit']
    a=ask('create-a',root,request,keyed='a',tag='new')
    lookup=dict(request,q4t_replay_only=True)
    ask('lookup-a',root,lookup,keyed='a',tag=a)
    erase('a',a)
    b=ask('create-b',root,request,keyed='b',tag='new')
    assert a!=b and result['requests'][1]['request_digest']==result['requests'][4]['request_digest']
    ask('stale-first-detail',url(a),status=409,error='stored_chat_history_changed')
    ask('stale-key',root,lookup,keyed='a',status=409,error='stored_write_outcome_unknown')
    ask('foreign',url(b),status=404,error='object_not_found',tenant='beta')
    verify('b',b)
    ask('messages-b',item+'/messages?q4t_history_id='+b,tag=b)
    erase('b',b)
    streaming=dict(request,stream=True,stream_options=dict(include_usage=True,include_obfuscation=False))
    multi=dict(streaming,n=2)
    c=ask('create-c',root,multi,keyed='c',tag='new')
    ask('lookup-c',root,dict(multi,q4t_replay_only=True),keyed='c',tag=c)
    verify('c',c,2)
    ask('messages-c',item+'/messages?q4t_history_id='+c,tag=c)
    erase('c',c)
    d=ask('create-d',root,streaming,tag='new')
    verify('d',d)
    erase('d',d)
    ask('transient',root,dict(request,store=False))
    assert len({a,b,c,d})==4 and len(result['requests'])==20
    assert proc.poll() is None and ingress.poll() is None and get('/readyz')[0]==200
    result.update(status='PROTOCOL_PASS')
    record()
    assert all(x=='42' for row in result['answers'].values() for x in row)
    result.update(status='PASS')
    record()
    return result
