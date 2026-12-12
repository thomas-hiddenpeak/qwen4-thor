"""Read original device bodies with the fixed SDK and the shipped strict Evals types."""
import base64
import gzip
import hashlib
import json
import sys
from pathlib import Path

import importlib
import openai
from openai.types.evals import RunRetrieveResponse
from openai.types.evals.runs import OutputItemRetrieveResponse
from pydantic import ValidationError

httpx = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[2]))
from tools.serve_responses.eval_client import EvalOutputItem, EvalRun

raw = json.loads(gzip.decompress((here / 'http.json.gz').read_bytes()))
def wire(label):
    return base64.b64decode(raw[label], validate=True)

receipt = json.loads((here / 'execution.json').read_bytes())['business']
last = next(name for name in raw if name.startswith('eval-read-') and json.loads(wire(name))['status'] == 'completed')
ev = json.loads(wire(last))
output = json.loads(wire('eval-output'))['data'][0]
output_list = wire('eval-output')
run_path = '/v1/evals/' + ev['eval_id'] + '/runs/' + ev['id']
routes = {'/v1/responses/' + receipt['response']: wire('stored'), run_path: wire(last),
          run_path + '/output_items':output_list}
lookups = []
def replay(request):
    lookups.append(request.url.path)
    assert request.method == 'GET'
    return httpx.Response(200, content=routes[request.url.path], headers={'Content-Type':'application/json'})

strict_failures = {}
for cls, resource in ((RunRetrieveResponse, ev), (OutputItemRetrieveResponse, output)):
    try:
        cls.model_validate(resource)
    except ValidationError as exc:
        strict_failures[cls.__name__] = sorted('.'.join(map(str, e['loc'])) for e in exc.errors())
assert strict_failures == {'RunRetrieveResponse':['error','name'],'OutputItemRetrieveResponse':['sample.error']}
with openai.OpenAI(api_key='offline', base_url='https://offline.invalid/v1', max_retries=0,
                   http_client=openai.DefaultHttpxClient(transport=httpx.MockTransport(replay), trust_env=False)) as client:
    res = client.responses.retrieve(receipt['response'])
    run = client.evals.runs.retrieve(ev['id'], eval_id=ev['eval_id'])
    page = client.evals.runs.output_items.list(ev['id'], eval_id=ev['eval_id'])
    assert len(page.data) == 1 and page.data[0].id == output['id']
    assert run.id == ev['id'] and run.result_counts.passed == 1
    assert run.data_source.sampling_params.tools[0].container.network_policy.domain_secrets is None
assert openai.__version__ == '3.55.1' and len(lookups) == 3
strict = EvalRun.model_validate(ev, strict=True)
sample = EvalOutputItem.model_validate(output, strict=True).sample
assert strict.id == run.id and sample.error is None and strict.error is None
policies = [res.tools[0].container.network_policy, strict.data_source.sampling_params.tools[0].container.network_policy]
assert all(policy.allowed_domains == ['127.0.0.1'] and policy.domain_secrets is None for policy in policies)
assert sample.output[0].content == res.output[-1].content[0].text == receipt['file_text']
print(json.dumps(dict(sdk=openai.__version__, response=res.id, run=run.id, output=output['id'],
                      sdk_routes=lookups, body_sha256=[hashlib.sha256(routes[x]).hexdigest() for x in lookups],
                      strict_eval_type_limits=strict_failures, answer=sample.output[0].content,
                      allowed_domains=policies[0].allowed_domains, returned_private_grants=0), indent=2))
