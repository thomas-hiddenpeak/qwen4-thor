"""Use the installed Python SDK to retrieve the same retained answer once."""
import json
import sys
import openai

if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, sys.argv[1])
from tools.serve_responses import stream_client as api

sample = json.load(sys.stdin)
port = int(sys.argv[2])
rid, version = sample['rid'], sample['version']
sent = []


def observe(request):
    assert not sent and request.url.host == '127.0.0.1' and request.method == 'GET'
    assert request.url.path == '/v1/responses/' + rid and request.url.query == b'beta=true'
    assert request.headers.get_list('openai-beta') == ['responses_multi_agent=v1']
    sent.append(request.method)


options = dict(event_hooks={'request': [observe]}, trust_env=False)
if not port:
    options['transport'] = httpx.MockTransport(lambda _: httpx.Response(200, json=sample['mock']))
with httpx.Client(**options) as transport:
    client = openai.OpenAI(api_key='local', base_url=f'http://127.0.0.1:{port}/v1', max_retries=0,
                           http_client=transport, timeout=8)
    def retrieve(selected):
        return api.retrieve_stored_response(client, sample['request'], response_id=rid, prompt_version=version,
                                            beta=True, multi_agent=selected)
    try:
        retrieve(False)
    except api.ResponseStreamProtocolError:
        assert not sent
    else:
        raise AssertionError('unselected read')
    reply = retrieve(True)
    assert sent == ['GET'] and api._field(reply,'id') == rid
    assert api._field(api._field(reply,'prompt'),'version') == version['version']
    outputs = api._field(reply, 'output')
    text = ''.join(api._field(part,'text') for m in outputs if api._field(m,'type')=='message'
                   for part in api._field(m,'content') if api._field(part,'type')=='output_text').strip()
    assert text == sample['expected']
    print(json.dumps(dict(sdk='python-'+openai.__version__,sent=sent,rid=rid,answer=text,version=version['version'])))
