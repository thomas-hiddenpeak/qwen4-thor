"""A large Batch Chat row and an independent online client over native TLS."""
from contextlib import closing
from http.client import HTTPSConnection
import json
import re
import ssl
import time

MIB = 1024**2


def run(port, ca, keys, model, out, get, proc, ingress, leaf, limitfd):
    del limitfd  # Use the existing limits, no pressure injection into the GPU service.
    state = dict(model_pid=proc.pid, ingress_pid=ingress.pid, samples=[], calls=[])
    context = ssl.create_default_context(cafile=ca)

    def save():
        (out/'business.json').write_text(json.dumps(state, indent=2)+'\n')

    def counters():
        return dict(s.split() for s in (leaf/'memory.events').read_text().splitlines())

    def checked(method, path, label, body=None, tenant='alpha', media='application/json'):
        with closing(HTTPSConnection('127.0.0.1', port, timeout=70, context=context)) as conn:
            conn.request(method, path, body, {'Authorization': 'Bearer '+keys[tenant],
                                              'Content-Type': media})
            r = conn.getresponse()
            raw = r.read(1 << 20)
            (out/(label+'.wire')).write_bytes(raw)
            state['calls'].append(dict(tenant=tenant, status=r.status, label=label,
                                       bytes=len(body or b'')))
            save()
            assert r.status == 200, (label, r.status, raw[:200])
            return json.loads(raw)

    def sample():
        code, raw = get('/metrics')
        assert code == 200 and proc.poll() is None and ingress.poll() is None
        def metric(name):
            match = re.search(rb'^q4t_'+re.escape(name.encode())+rb' ([0-9.eE+-]+)$', raw, re.M)
            assert match, name
            return int(float(match[1]))
        return dict(body=metric('request_body_bytes'), shared=metric('optional_memory_reserved_bytes'),
                    reserved=metric('client_batch_rate_reserved_tokens{client="alpha"}'),
                    settled=metric('client_batch_rate_settled_tokens_total{client="alpha"}'),
                    online=metric('client_rate_settled_tokens_total{client="beta"}'),
                    batch_online=metric('client_rate_settled_tokens_total{client="alpha"}'))

    def inspect():
        code, raw = get('/v1/config')
        assert code == 200
        return json.loads(raw)['batches']

    def encode(value):
        return json.dumps(value, separators=(',', ':')).encode()

    def reply_ok(value):
        choice = value['choices'][0]
        assert choice['message']['content'].strip() == '42' and choice['finish_reason'] == 'stop'

    events = counters()
    assert get('/readyz')[0] == 200 and int((leaf/'memory.high').read_text()) == 20480*MIB
    assert int((leaf/'memory.max').read_text()) == 24576*MIB
    state['initial_jobs'] = inspect()
    first = state['initial'] = sample()
    assert not state['initial_jobs']['owned'] and not first['body'] and not first['reserved']
    prompt = 'What is 17 + 25? Reply with just the number.'
    def request(pad):
        return dict(model=model, messages=[dict(role='user',content=' '*pad+prompt)],
                    temperature=0, seed=42, max_tokens=32, chat_template_kwargs=dict(enable_thinking=False),
                    stream=False)
    endpoint = '/v1/chat/completions'
    body = request(70000)
    state['body_bytes'] = len(encode(body))
    line = encode(dict(custom_id='batch-memory-1', method='POST', url=endpoint, body=body))+b'\r\n'
    (out/'input.jsonl').write_bytes(line)
    wire = (b'--b\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nbatch'
            b'\r\n--b\r\nContent-Disposition: form-data; name="file"; filename="input.jsonl"'
            b'\r\n\r\n'+line+b'\r\n--b--\r\n')
    file = checked('POST','/v1/files','upload',wire,media='multipart/form-data; boundary=b')
    created = checked('POST','/v1/batches','create',encode(dict(input_file_id=file['id'],
                      endpoint=endpoint, completion_window='24h')))
    assert created['status'] == 'validating'
    end = time.monotonic()+65
    samples = state['samples']
    for i in range(500):
        row = sample()
        if not samples or samples[-1] != row:
            samples.append(row)
            save()
        if i % 5 == 0:
            jobs = inspect()
            if not jobs['owned']:
                break
        if time.monotonic() > end:
            break
        time.sleep(.02 if i < 150 else .18)
    state['final_jobs'] = inspect()
    save()
    batch = checked('GET','/v1/batches/'+created['id'],'result')
    if batch.get('error_file_id'):
        checked('GET','/v1/files/'+batch['error_file_id']+'/content','error')
    assert batch['status'] == 'completed' and batch['request_counts'] == dict(total=1,completed=1,failed=0)
    answer = checked('GET','/v1/files/'+batch['output_file_id']+'/content','output')
    assert answer['custom_id']=='batch-memory-1' and answer['response']['status_code']==200
    online = checked('POST',endpoint,'online',encode(request(0)),tenant='beta')
    state['final'] = final = sample()
    state['events'] = dict(before=events, after=counters())
    state['ready'] = get('/readyz')[0]
    save()
    reply_ok(answer['response']['body'])
    reply_ok(online)
    assert not state['final_jobs']['owned'] and not state['final_jobs']['reserved_result_bytes']
    assert not final['body'] and not final['reserved'] and final['shared']==first['shared']
    assert final['online']-first['online']==online['usage']['total_tokens']
    assert final['batch_online']==first['batch_online']
    total = answer['response']['body']['usage']['total_tokens']
    assert final['settled']-first['settled']==batch['usage']['total_tokens']==total
    assert counters()==events and state['ready']==200
    state['status']='PASS'
    save()
    return state
