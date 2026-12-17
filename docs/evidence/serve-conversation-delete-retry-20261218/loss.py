"""Drop a real 200 below the SDK, after saving a replacement on another connection."""
import json
from pathlib import Path
import hashlib
import ssl
import sys

import httpx
import openai

config = json.load(sys.stdin)
out = Path(config['out'])
context = ssl.create_default_context(cafile=config['ca'])
origin = 'https://127.0.0.1:' + str(config['port'])
root = '/v1/conversations'
result = dict(status='PENDING', requests=[], answers={}, sdk=openai.__version__,
              model_pid=config['model_pid'], ingress_pid=config['ingress_pid'])
keys = config['keys']


def save():
    (out/'business.json').write_text(json.dumps(result, indent=2)+'\n')


def record(name, tenant, req, response, expected):
    assert len(result['requests']) < 24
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


assert openai.__version__ == '2.8.1'
caps = ask('capabilities', 'GET', '/v1/capabilities', 200)
assert caps['conversations']['delete_retry'] == dict(
    header='X-Stainless-Retry-Count', operations=['delete', 'item_delete'],
    positive_count_status=409, code='stored_write_outcome_unknown', automatic_retry=False)
created = ask('create', 'POST', root, 200, dict(metadata={'stage': 'initial'}))
cid = created['id']
path = root+'/'+cid
items = path+'/items'
source = Path(__file__).resolve().parents[2]/'docs/evidence/serve-combined-delivery-20261217/issued.json'
tool = dict(type='function', name='read_release_record',
            description='Read the device publication revision.', strict=True,
            parameters=dict(type='object', properties={}, required=[], additionalProperties=False))
base = dict(model=config['model'], store=True, temperature=0, conversation=cid,
            reasoning=dict(effort='none'), max_output_tokens=128, tools=[tool],
            parallel_tool_calls=False)
initial = ask('tool', 'POST', '/v1/responses', 200, dict(
    base, instructions='Call read_release_record with {} to obtain the real revision.',
    input='Please look up the actual device publication revision now.',
    tool_choice=dict(type='function', name=tool['name'])))
assert initial['status']=='completed' and initial['usage']['output_tokens'] > 0
calls = [v for v in initial['output'] if v['type']=='function_call']
assert len(calls)==1 and calls[0]['name']==tool['name'] and json.loads(calls[0]['arguments'])=={}
call_id = calls[0]['call_id']
data = source.read_bytes()
revision = json.loads(data)['publication']['publication_revision']
assert revision == 794
result.update(tool_reads=1, record_sha256=hashlib.sha256(data).hexdigest(),
              revision=revision, call_id=call_id)
output = dict(type='function_call_output', call_id=call_id,
              output=json.dumps(dict(publication_revision=revision)))
appended = ask('append', 'POST', items, 200, dict(items=[output]))
assert len(appended['data']) == 1 and not appended['has_more']
saved = appended['data'][0]
iid = saved['id']
assert all(saved[key] == value for key, value in output.items())
item = items+'/'+iid


class LoseAcknowledgment(httpx.HTTPTransport):
    def handle_request(self, request):
        assert request.method == 'DELETE' and str(request.url)==origin+target
        assert request.headers['authorization']=='Bearer '+keys['alpha']
        index = len(attempts)
        assert index < 2 and request.headers.get_list('x-stainless-retry-count') == [str(index)]
        attempts.append(index)
        if index == 0:
            if target == item:
                response = super().handle_request(request)
                try:
                    value = record('erase-item', 'alpha', request, response, 200)
                    assert value['id']==cid and value['object']=='conversation'
                finally:
                    response.close()
                assert ask('missing-item', 'GET', item, 404)['error']['code']=='object_not_found'
                joined = ask('reattach', 'POST', items, 200,
                             dict(items=[dict(type='item_reference', id=iid)]))
                assert joined['data']==[saved]
                raise httpx.ReadError('simulated lost item acknowledgment', request=request)
            # Drop the first request before it reaches the endpoint. Commit a
            # new revision while the original caller cannot know the outcome.
            changed = ask('update', 'POST', path, 200, dict(metadata=dict(stage='later')))
            assert changed['metadata']==dict(stage='later')
            raise httpx.ReadError('simulated lost conversation request', request=request)
        response = super().handle_request(request)
        error = record('retry-'+label, 'alpha', request, response, 409)
        assert error['error']['code']=='stored_write_outcome_unknown'
        assert response.headers.get_list('x-should-retry')==['false']
        return response


result['sdk_attempts'] = {}
for label, target in [('item', item), ('conversation', path)]:
    attempts = []
    with httpx.Client(transport=LoseAcknowledgment(verify=context, trust_env=False),
                      trust_env=False, timeout=60) as http:
        client = openai.OpenAI(api_key=keys['alpha'], base_url=origin+'/v1',
                               max_retries=2, http_client=http)
        try:
            if target == item:
                client.conversations.items.delete(iid, conversation_id=cid)
            else:
                client.conversations.delete(cid)
            raise AssertionError('accepted stale delete')
        except openai.ConflictError as error:
            assert error.status_code == 409 and error.code=='stored_write_outcome_unknown'
            result['sdk_attempts'][label] = dict(counts=attempts, exception=type(error).__name__)
    assert attempts==[0,1]
    if target == item:
        assert ask('kept-item', 'GET', item, 200)==saved
        assert ask('foreign', 'GET', item, 404, tenant='beta')['error']['code']=='object_not_found'
    else:
        kept = ask('kept-conversation', 'GET', path, 200)
        assert kept['id']==cid and kept['metadata']==dict(stage='later')
follow = ask('answer', 'POST', '/v1/responses', 200, dict(
    base, tool_choice='none',
    instructions='Respond with only the numeric publication_revision from the returned tool result.',
    input='What revision did the tool report? Reply with just the number.'))
assert follow['status']=='completed' and follow['usage']['output_tokens']>0
assert not any(v['type']=='function_call' for v in follow['output'])
result['answers']['revision'] = ''.join(part['text'] for v in follow['output']
    if v['type']=='message' for part in v['content'] if part['type']=='output_text').strip()
page = ask('history', 'GET', items, 200)
assert not page['has_more'] and [v for v in page['data'] if v['type']=='function_call_output']==[saved]
assert ask('fresh-item', 'DELETE', item, 200, count='0')['id']==cid
assert ask('gone-item', 'GET', item, 404)['error']['code']=='object_not_found'
assert ask('fresh-conversation', 'DELETE', path, 200)['deleted']
assert ask('gone-conversation', 'GET', path, 404)['error']['code']=='object_not_found'
result.update(status='PROTOCOL_PASS')
save()
assert result['answers']['revision']==str(revision), result['answers']
result.update(status='PASS')
save()
