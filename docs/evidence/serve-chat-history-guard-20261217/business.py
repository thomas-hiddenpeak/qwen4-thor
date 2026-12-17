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
    cid = 'chatcmpl-guard-thor'
    item = root + '/' + cid
    edit_key = secrets.token_hex(24)
    edit = {'metadata': {'test': 'edited'}}
    lookup = dict(edit, q4t_replay_only=True)
    def record():
        (out/'business.json').write_text(json.dumps(result, indent=2)+'\n')
    def ask(name, path, data=None, *, status=200, tenant='alpha', delete=False, keyed=False):
        assert proc.poll() is None and ingress.poll() is None
        assert len(result['requests']) < 22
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
            if status==200 and method=='GET':
                assert len(tags)==1 and re.fullmatch('[0-9a-f]{32}',tags[0])
            else:
                assert not tags
            value=json.loads(raw)
            if status==409:
                assert value['error']['code']=='stored_chat_history_changed' and retry==['false']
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
        return request, data

    from tools.examples.chat_client import ChatClient
    api = ChatClient(f'https://127.0.0.1:{port}/v1', api_key=keys['alpha'], ca_file=str(ca), timeout=50)
    connect = api._open

    def turn(name, request, answer):
        names = iter(['detail-'+name, 'first-'+name, 'last-'+name])

        def trace(req, timeout):
            name = next(names)
            assert req.get_method() == 'GET'
            opened = connect(req, timeout)
            read = opened.read

            def capture(size=-1):
                raw = read(size)
                (out/(name+'.wire')).write_bytes(raw)
                result['requests'].append(dict(name=name,tenant='alpha',method='GET',
                    path=req.selector,status=opened.status,keyed=False,
                    history=opened.headers.get_all('X-Q4T-Chat-History',[]),
                    retry=opened.headers.get_all('X-Should-Retry',[])))
                record()
                return raw

            opened.read = capture
            return opened

        api._open = trace
        readback = api.stored_turn(cid, request, page_size=1, expected_count=2)
        assert next(names, None) is None
        assert readback['messages'] == request['messages']
        assert readback['completion'].message['content'] == answer['choices'][0]['message']['content']
        assert json.loads((out/('detail-'+name+'.wire')).read_bytes()) == answer
        tag = readback['history_id']
        assert all(r['history']==[tag] for r in result['requests'][-3:])
        assert all('q4t_history_id='+tag in r['path'] for r in result['requests'][-2:])
        return '?q4t_history_id='+tag

    first,a = create('create-a','A','What is 17 + 25? Reply with just the number.')
    prior = turn('a',first,a)
    assert ask('edit-a',item+prior,edit,keyed=True)==dict(a,**edit)
    assert ask('lookup-a',item+prior,lookup,keyed=True)==dict(a,**edit)
    assert ask('latest-a',item+prior)==dict(a,**edit)
    assert ask('erase-a',item+prior,delete=True)['deleted']
    second,b = create('create-b','B','What is 19 + 24? Reply with just the number.')
    ask('stale-detail',item+prior,status=409)
    ask('stale-messages',item+'/messages'+prior+'&limit=1',status=409)
    ask('stale-post',item+prior,edit,status=409)
    ask('stale-lookup',item+prior,lookup,keyed=True,status=409)
    ask('stale-erase',item+prior,delete=True,status=409)
    current = turn('b',second,b)
    assert prior != current
    ask('foreign',item+current,delete=True,status=404,tenant='beta')
    assert ask('latest-b',item+current)==b
    assert ask('erase-b',item+current,delete=True)['deleted']
    ask('gone',item+current,status=404)
    assert len(result['requests']) == 21
    assert proc.poll() is None and ingress.poll() is None and get('/readyz')[0]==200
    result.update(status='PROTOCOL_PASS')
    record()
    assert result['answers']=={'create-a':'42','create-b':'43'}
    result.update(status='PASS')
    record()
    return result
