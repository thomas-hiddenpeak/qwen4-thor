"""A real TLS reader interrupted by metadata edits, deletion and a new creation."""
from contextlib import closing
from http.client import HTTPSConnection
import json
from pathlib import Path
import re
import secrets
import ssl


def run(port, ca, keys, model, out, get, proc, ingress):
    result = dict(model_pid=proc.pid, ingress_pid=ingress.pid, requests=[], answers={})
    context = ssl.create_default_context(cafile=ca)
    root = '/v1/chat/completions'
    cid = 'chatcmpl-history-thor'
    item = root + '/' + cid
    pages = item + '/messages?order=asc&limit=1'
    edit_key = secrets.token_hex(24)
    edit = {'metadata': {'test': 'edited'}}
    lookup = dict(edit, q4t_replay_only=True)
    def record():
        (out/'business.json').write_text(json.dumps(result, indent=2)+'\n')
    def ask(name, path, data=None, *, status=200, tenant='alpha', delete=False, keyed=False):
        assert proc.poll() is None and ingress.poll() is None
        assert len(result['requests']) < 20
        headers = {'Authorization':'Bearer '+keys[tenant]}
        if keyed:
            headers['Idempotency-Key'] = edit_key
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
            raw=reply.read(1<<20)
            assert len(raw)==int(reply.getheader('Content-Length'))
            (out/(name+'.wire')).write_bytes(raw)
            tags=reply.headers.get_all('X-Q4T-Chat-History',[])
            retry=reply.headers.get_all('X-Should-Retry',[])
            result['requests'].append(dict(name=name,tenant=tenant,method=method,path=path,
                status=reply.status,history=tags,retry=retry,keyed=keyed))
            record()
            assert reply.status==status,(name,reply.status,raw[:224])
            if status==200 and path.startswith(pages):
                assert len(tags)==1 and re.fullmatch('[0-9a-f]{32}',tags[0])
            else:
                assert not tags
            value=json.loads(raw)
            if status==409:
                assert value['error']['code']=='stored_write_outcome_unknown' and retry==['false']
            if status==404:
                assert value['error']['code']=='object_not_found'
            return value

    def create(name, code, question):
        messages = [dict(role='system', content='Answer with a single number. Exercise '+code+'.'),
                    dict(role='user', content=question)]
        request = dict(model=model, messages=messages, request_id=cid, cancel_token=secrets.token_hex(32),
                       temperature=0,seed=42,max_tokens=32,chat_template_kwargs={'enable_thinking':False},
                       store=True,metadata={'test':code},stream=False)
        data = ask(name,root,request)
        assert data['id']==cid and data['metadata']==request['metadata']
        choice = data['choices'][0]
        result['answers'][name]=choice['message']['content'].strip()
        assert choice['finish_reason']=='stop'
        return messages, data

    def page(name, path, expected):
        data=ask(name,path)
        assert data['object']=='list' and len(data['data'])==1
        row=data['data'][0]
        assert data['first_id']==data['last_id']==row['id']
        assert {k:row[k] for k in expected}==expected
        assert data['has_more']==(path==pages)
        return data['last_id'],result['requests'][-1]['history'][0]

    first,a = create('create-a','A','What is 17 + 25? Reply with just the number.')
    cursor,old = page('first-a',pages,first[0])
    suffix=pages+'&after='+cursor
    assert ask('edit',item,edit,keyed=True)==dict(a,**edit)
    assert ask('lookup',item,lookup,keyed=True)==dict(a,**edit)
    last,continuation=page('last-a',suffix,first[1])
    assert continuation==old
    ask('foreign-a',pages,status=404,tenant='beta')
    assert ask('erase-a',item,delete=True)['deleted']
    ask('missing',suffix,status=404)
    second,b = create('create-b','B','What is 19 + 24? Reply with just the number.')
    same,current=page('first-b',pages,second[0])
    assert same==cursor and current!=old
    assert page('last-b',suffix,second[1])==(last,current)
    ask('old-lookup',item,lookup,keyed=True,status=409)
    ask('old-edit',item,edit,keyed=True,status=409)
    assert ask('kept',item)==b
    ask('foreign-b',suffix,status=404,tenant='beta')
    question = dict(role='user',content='What is 17 + 25? Reply with just the number.')
    check=ask('online',root,dict(model=model,messages=[question],temperature=0,seed=42,
        max_tokens=32,chat_template_kwargs={'enable_thinking':False},stream=False),tenant='beta')
    result['answers']['online']=check['choices'][0]['message']['content'].strip()
    assert check['choices'][0]['finish_reason']=='stop'
    assert ask('erase-b',item,delete=True)['deleted']
    ask('gone',pages,status=404)
    assert proc.poll() is None and ingress.poll() is None and get('/readyz')[0]==200
    result.update(status='PROTOCOL_PASS')
    record()
    assert result['answers']=={'create-a':'42','create-b':'43','online':'42'},result['answers']
    result.update(status='PASS')
    record()
    return result
