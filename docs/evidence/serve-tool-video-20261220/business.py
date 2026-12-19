"""Typed tool results and video across two completed calls and a real SSE disconnect."""
from contextlib import closing
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import base64
import ssl
import time


def run(port, ca, keys, model, out, get, proc, ingress):
    stage = Path(__file__).resolve().parent
    result = dict(model_pid=proc.pid, ingress_pid=ingress.pid, requests=[], status='INCOMPLETE',
                  errors=[], answers={}, counts={})
    context = ssl.create_default_context(cafile=ca)
    base = '/v1/conversations'
    api = '/v1/responses'
    counter = api + '/input_tokens'

    def snapshot():
        (out/'business.json').write_text(json.dumps(result, indent=2) + '\n')

    def check():
        assert proc.poll() is None and ingress.poll() is None and get('/readyz')[0] == 200

    def call(name, path, payload=None, status=200, owner='alpha', delete=False):
        assert len(result['requests']) < 25
        check()
        headers = {'Authorization': 'Bearer ' + keys[owner]}
        method, body = ('DELETE' if delete else 'GET'), None
        if payload is not None:
            method = 'POST'
            if isinstance(payload, bytes):
                headers['Content-Type'] = 'multipart/form-data; boundary=fixture'
                body = payload
            else:
                headers['Content-Type'] = 'application/json'
                body = json.dumps(payload, separators=(',', ':')).encode()
            (out/(name+'.request')).write_bytes(body)
        with closing(HTTPSConnection('127.0.0.1', port, timeout=45, context=context)) as client:
            start = time.monotonic()
            client.request(method, path, body, headers)
            response = client.getresponse()
            if name=='interrupted' and response.status==200:
                raw=b''
                while len(raw)<65536:
                    line=response.readline(65536)
                    assert line
                    raw+=line
                    if not line.strip() and b'data: ' in raw:
                        break
            else:
                raw = response.read(1 << 20)
            elapsed = time.monotonic() - start
        assert len(raw) < (1 << 20) and not any(k.encode() in raw for k in keys.values())
        (out/(name+'.wire')).write_bytes(raw)
        record = dict(name=name, owner=owner, method=method, path=path,
                      actual=response.status, expected=status, seconds=elapsed,
                      request=hashlib.sha256(body or b'').hexdigest(), reply=hashlib.sha256(raw).hexdigest())
        result['requests'].append(record)
        if response.status != status:
            result['errors'].append([name, response.status, status])
        snapshot()
        assert response.status < 500, (name, response.status, raw[:150])
        check()
        if name in ('interrupted','resumed') and response.status==200:
            return [json.loads(line[6:]) for line in raw.splitlines()
                    if line.startswith(b'data: ') and line[6:]!=b'[DONE]']
        return json.loads(raw)

    def upload(name, filename, content):
        prefix = ('--fixture\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
                  '--fixture\r\nContent-Disposition: form-data; name="file"; filename="' +
                  filename + '"\r\nContent-Type: application/octet-stream\r\n\r\n')
        raw = prefix.encode() + content + b'\r\n--fixture--\r\n'
        reply = call(name, '/v1/files', raw)
        assert reply['filename'] == filename and reply['bytes'] == len(content)
        return reply['id']

    root = stage.parents[1]
    files = root/'tests/fixtures/file_video'
    forward = upload('mp4', 'clip.mp4', (files/'transition.mp4').read_bytes())
    reverse = upload('webm', 'clip.webm', (files/'blue-red.webm').read_bytes())
    from capture import samples
    revision = json.loads((root/'docs/evidence/serve-combined-delivery-20261217/issued.json')
                          .read_bytes())['publication']['publication_revision']
    tools, prompt, calls, a = samples(revision)
    prompt['content'] = ('Use the version tool result for rev and the video tool result for the '
                         'first and last dominant color. Read the actual frames. Use lowercase '
                         'English colors for start and end. Return the required fields.')
    header = [dict(type='additional_tools', role='developer', tools=tools), prompt, *calls]
    cid = call('create', base, dict(items=header))['id']
    page = base + '/' + cid + '/items?order=asc'
    saved = call('before', page)['data']
    assert len(saved) == 4
    colors = ['red', 'green', 'blue', 'yellow', 'cyan', 'magenta', 'black', 'white']
    fields = dict(rev=dict(type='integer'), start=dict(type='string', enum=colors),
                  end=dict(type='string', enum=colors))
    schema = dict(type='object', additionalProperties=False, required=list(fields), properties=fields)
    text = dict(format=dict(type='json_schema', name='audit', strict=True, schema=schema))

    def media(fid):
        return dict(type='function_call_output', call_id='cvideo',
                    output=[dict(type='input_file', file_id=fid)])

    b = media(forward)
    regular = dict(model=model, reasoning=dict(effort='none'), text=text,
                   tool_choice='none', conversation=cid)

    def body(items, **options):
        return dict(regular, input=items, **options)

    def generate(data):
        return dict(data, store=True, temperature=0, seed=42, max_output_tokens=128)

    def reject(name, req, path, code='invalid_request'):
        for suffix, route, payload in [('-count',counter,req), ('',api,generate(req))]:
            r = call(name+suffix, route, payload, 400)
            if (r.get('error',{}).get('code'),r.get('error',{}).get('param')) != (code,path):
                result['errors'].append([name+suffix,'contract', r.get('error')])

    reject('partial',body([a]),'conversation')
    reject('wrong',body([b,dict(a, output='{"rev":"wrong"}')]),'input[1].output','invalid_tool_output')
    reject('ambiguous',body([dict(b,call_id=None),a]),'input[0].call_id')
    assert call('unchanged',page)['data'] == saved
    direct = {k:v for k,v in regular.items() if k!='conversation'}
    reject('absent',dict(direct, input=[*header,a]), 'input[3]')
    # One saved conversation receives the actual results. The plain requests
    # use explicit, identical call history without altering the conversation.
    first = dict(direct,input=[*header,a,b])
    last = dict(direct,input=[*header,media(reverse),a])
    reverse_order = body([b,a])

    def count(name,payload):
        r=call(name+'-count',counter,payload)
        result['counts'][name]=r.get('input_tokens')
        assert result['counts'][name], (name,r.get('error'))

    def answer(name, r, start, end):
        raw = ''.join(part['text'] for row in r.get('output',[]) if row['type']=='message'
                      for part in row['content'] if part['type']=='output_text')
        try:
            obj=json.loads(raw)
        except ValueError:
            obj=raw
        consumed = (r.get('usage') or {}).get('input_tokens')
        result['answers'][name]=dict(answer=obj,prompt=consumed)
        if r.get('status')!='completed' or consumed!=result['counts'][name]:
            result['errors'].append([name, 'state or count',r.get('error'),consumed])
        if obj!=dict(rev=revision,start=start,end=end):
            result['errors'].append([name,'answer',obj])
        snapshot()

    count('forward',first)
    answer('forward',call('forward',api,generate(first)),'red','blue')
    count('swapped',last)
    answer('swapped',call('swapped',api,generate(last)),'blue','red')
    count('reverse',reverse_order)
    job = dict(generate(reverse_order),background=True,stream=True,stream_options=dict(include_obfuscation=False))
    prefix = call('interrupted',api,job)
    rid = prefix[0]['response']['id']
    assert len(prefix)==1 and prefix[0]['sequence_number']==0
    resource = api+'/'+rid
    # Stored background work may still be in flight when the client closes.
    call('foreign',resource,None,404,'beta')
    time.sleep(4)
    stream = call('resumed',resource+'?stream=true&starting_after=0')
    events = prefix + stream
    assert [e['sequence_number'] for e in events] == list(range(len(events)))
    assert events[-1]['type']=='response.completed', events[-1]['type']
    full=call('full',resource)
    assert full==events[-1]['response']
    answer('reverse',full,'red','blue')
    rows=call('page',page)['data']
    assert rows[:4]==saved and [i['call_id'] for i in rows[4:6]]==['cvideo','cversion']
    assert rows[4]['output']==b['output'] and rows[5]['output']==a['output']
    assert len([i for i in rows if i['type']=='function_call_output'])==2
    snapshot()
    assert not result['errors'], result['errors']
    result['status']='PASS'
    snapshot()
    return result
