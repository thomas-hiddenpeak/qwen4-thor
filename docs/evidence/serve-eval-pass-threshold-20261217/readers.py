"""Replay real Evals results and single-fault edits through a named Python SDK."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def cases():
    wire = json.loads(gzip.decompress((HERE/'wire.json.gz').read_bytes()))
    read = lambda key: json.loads(wire[key+'.wire'])
    run, item = read('test-poll2'), read('detail')
    passed = read('control-page')['data'][0]
    assert item['status'] == 'fail' and passed['status'] == 'pass'
    for name, payload in [('queued',read('test-run')), ('running',read('test-poll0')),
                          ('done',run), ('passed',passed), ('failed',item)]:
        yield name, payload, True
    partial = deepcopy(item)
    partial['status'] = 'error'
    partial['sample']['error'] = {'code':'invalid_request','message':'Missing reference'}
    partial['results'] = partial['results'][:1]
    yield 'partial-error',partial,True
    failed = deepcopy(run)
    failed['result_counts'].update(errored=1, failed=0)
    for index, counter in enumerate(failed['per_testing_criteria_results']):
        counter.update(passed=int(index == 0), failed=0)
    yield 'partial-counts',failed,True
    yield 'extended', dict(item, future_field={'version':3}), True
    yield 'empty-criteria',dict(passed, results=[]),True
    yield 'pass-with-failed-grade',dict(item, status='pass'),False
    yield 'fail-without-failed-grade',dict(passed, status='fail'),False
    yield 'error-without-cause',dict(item, status='error'),False
    for name, edits in [('total',dict(total=2)), ('negative',dict(passed=-1,failed=2)),
                        ('unsafe',dict(total=2**53, failed=2**53))]:
        yield name,dict(run,result_counts=dict(run['result_counts'],**edits)),False
    for name, edits in [('partial-no-error',dict(passed=0)), ('excess',dict(passed=2)),
                        ('negative-criterion',dict(passed=-1,failed=2))]:
        changed = deepcopy(run)
        changed['per_testing_criteria_results'][0].update(edits)
        yield name,changed,False
    changed = read('control-poll3')
    changed['per_testing_criteria_results'][0].update(passed=0, failed=1)
    yield 'passed-row-criterion-failed',changed,False


def variants():
    for label, resource, valid in cases():
        kind = resource['object']
        yield label,kind,valid,resource
        yield label+'-page',kind,valid,dict(object='list',data=[resource],first_id=resource['id'],
                                             last_id=resource['id'],has_more=False)


def replay():
    import importlib
    import openai
    httpx = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split(".")[0])
    sys.path.insert(0, sys.argv[2] if len(sys.argv)>2 else str(ROOT))
    from tools.serve_responses.eval_client import EvalRun, EvalPage, EvalOutputItem
    outcomes = {}
    requests = 0
    def reply(request):
        nonlocal requests
        assert request.method=='GET' and request.url.path==path
        requests += 1
        return httpx.Response(200, json=payload)
    http = openai.DefaultHttpxClient(transport=httpx.MockTransport(reply), trust_env=False)
    with openai.OpenAI(api_key='fixture',base_url='http://offline.invalid/v1',max_retries=0,
                       http_client=http,_strict_response_validation=True) as client:
        for label,kind,valid,payload in variants():
            page = label.endswith('-page')
            obj = payload['data'][0] if page else payload
            eval_id = obj['eval_id']
            path = '/v1/evals/'+eval_id+'/runs'
            api = client.evals.runs
            if kind=='eval.run':
                model = EvalRun
                params = dict(eval_id=eval_id)
            else:
                model = EvalOutputItem
                params = dict(eval_id=eval_id,run_id=obj['run_id'])
                api = api.output_items
                path += '/'+obj['run_id']+'/output_items'
            if page:
                raw = api.with_raw_response.list(**params)
                model = EvalPage[model]
            else:
                path += '/'+obj['id']
                raw = api.with_raw_response.retrieve(obj['id'],**params)
            try:
                response = raw.parse(to=model)
            except openai.APIResponseValidationError:
                outcomes[label] = False
            else:
                assert response.to_dict()==payload
                outcomes[label] = True
    assert requests==len(outcomes)
    print(json.dumps(dict(version=openai.__version__,requests=requests,accepted=outcomes)))


if __name__=='__main__':
    if sys.argv[1]=='cases':
        print(json.dumps(list(variants())))
    else:
        replay()
