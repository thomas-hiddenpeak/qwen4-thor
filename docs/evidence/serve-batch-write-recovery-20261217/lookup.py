"""Named Python SDK recovery against the isolated CPU TLS fixture."""
import json
import ssl
import sys

import openai

args = json.load(sys.stdin)
observations = []


def trace(request):
    assert request.method == 'POST' and request.url.path == '/receipt/v1/batches'
    assert request.headers['Idempotency-Key'] == 'sample'
    assert json.loads(request.content) == dict(args['body'], q4t_replay_only=True)
    observations.append(request.method)


events = {'request': [trace]}
context = ssl.create_default_context(cafile=args['ca'])
for tenant in ('owner', 'other'):
    transport = openai.DefaultHttpxClient(verify=context, trust_env=False, event_hooks=events)
    with openai.OpenAI(base_url=args['url'], api_key=args[tenant], http_client=transport,
                       max_retries=0, timeout=8) as client:
        try:
            result = client.batches.create(**args['body'], extra_headers={'Idempotency-Key': 'sample'},
                                            extra_body={'q4t_replay_only': True})
            assert tenant == 'owner' and result.id == args['done']['id']
            assert result.status == 'completed' and result.output_file_id == args['done']['output_file_id']
        except openai.APIStatusError as error:
            assert tenant == 'other' and error.status_code == 409
            assert error.response.json()['error']['code'] == 'stored_write_outcome_unknown'
assert observations == ['POST', 'POST']
print(json.dumps(dict(version=openai.__version__, calls=2, batch=args['done']['id'], foreign=409)))
