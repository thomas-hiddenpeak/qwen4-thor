"""Drop a real 200 below the SDK, after saving a replacement on another connection."""
import json
from pathlib import Path
import secrets
import ssl
import sys

import httpx
import openai

config = json.load(sys.stdin)
out = Path(config['out'])
context = ssl.create_default_context(cafile=config['ca'])
origin = 'https://127.0.0.1:' + str(config['port'])
cid = 'chatcmpl-delete-retry-thor'
root = '/v1/chat/completions'
item = root + '/' + cid
result = dict(status='PENDING', requests=[], answers={}, sdk=openai.__version__,
              model_pid=config['model_pid'], ingress_pid=config['ingress_pid'])
keys = config['keys']


def save():
    (out/'business.json').write_text(json.dumps(result, indent=2)+'\n')


def record(name, tenant, req, response, expected):
    raw = response.read()
    assert len(raw) == int(response.headers['content-length']) < 1 << 20
    (out/(name+'.wire')).write_bytes(raw)
    result['requests'].append(dict(
        name=name, method=req.method, path=req.url.path, tenant=tenant,
        count=req.headers.get_list('x-stainless-retry-count'),
        status=response.status_code, retry=response.headers.get_list('x-should-retry')))
    save()
    assert response.status_code == expected, (name, response.status_code)
    return response.json()


def ask(name, method, path, expected, data=None, tenant='alpha', count=None):
    headers = {'Authorization': 'Bearer '+keys[tenant]}
    if count is not None:
        headers['X-Stainless-Retry-Count'] = count
    if data is not None:
        public = {k: v for k, v in data.items() if k != 'cancel_token'}
        (out/(name+'.request')).write_text(json.dumps(public))
    with httpx.Client(verify=context, trust_env=False, timeout=65) as client:
        request = client.build_request(method, origin+path, json=data, headers=headers)
        return record(name, tenant, request, client.send(request), expected)


def create(label, prompt):
    request = dict(model=config['model'], request_id=cid, store=True,
                   messages=[dict(role='user', content=prompt)],
                   metadata=dict(test=label), cancel_token=secrets.token_hex(32),
                   temperature=0, seed=42, max_tokens=32, stream=False,
                   chat_template_kwargs=dict(enable_thinking=False))
    reply = ask(label, 'POST', root, 200, request)
    assert reply['id'] == cid and reply['metadata'] == request['metadata']
    assert reply['choices'][0]['finish_reason'] == 'stop'
    result['answers'][label] = reply['choices'][0]['message']['content'].strip()
    save()
    return reply


class LoseAcknowledgment(httpx.HTTPTransport):
    def handle_request(self, request):
        assert request.method == 'DELETE' and str(request.url) == origin+item
        assert request.headers['authorization'] == 'Bearer '+keys['alpha']
        index = len(attempts)
        assert index < 2 and request.headers.get_list('x-stainless-retry-count') == [str(index)]
        attempts.append(index)
        response = super().handle_request(request)
        if index == 0:
            try:
                value = record('erase-a', 'alpha', request, response, 200)
                assert value == dict(id=cid, object='chat.completion.deleted', deleted=True)
            finally:
                response.close()
            assert ask('missing', 'GET', item, 404)['error']['code'] == 'object_not_found'
            saved.append(create('create-b', 'What is 19 + 24? Reply with just the number.'))
            raise httpx.ReadError('simulated lost acknowledgment', request=request)
        error = record('sdk-retry', 'alpha', request, response, 409)
        assert error['error']['code'] == 'stored_write_outcome_unknown'
        assert response.headers.get_list('x-should-retry') == ['false']
        return response


assert openai.__version__ == '2.8.1'
attempts, saved = [], []
create('create-a', 'What is 17 + 25? Reply with just the number.')
with httpx.Client(transport=LoseAcknowledgment(verify=context, trust_env=False),
                  trust_env=False, timeout=60) as http:
    client = openai.OpenAI(api_key=keys['alpha'], base_url=origin+'/v1',
                           max_retries=2, http_client=http)
    try:
        client.chat.completions.delete(cid)
        raise AssertionError('retry accepted')
    except openai.ConflictError as error:
        assert error.status_code == 409 and error.code == 'stored_write_outcome_unknown'
        result['sdk_exception'] = type(error).__name__
assert attempts == [0, 1] and len(saved) == 1
assert ask('kept', 'GET', item, 200) == saved[0]
assert ask('foreign', 'GET', item, 404, tenant='beta')['error']['code'] == 'object_not_found'
assert ask('erase-b', 'DELETE', item, 200, count='0')['deleted']
assert ask('gone', 'GET', item, 404)['error']['code'] == 'object_not_found'
result.update(status='PROTOCOL_PASS')
save()
assert result['answers'] == {'create-a': '42', 'create-b': '43'}
result.update(status='PASS')
save()
