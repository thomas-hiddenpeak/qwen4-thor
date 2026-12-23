"""Run one stock SDK through the same native Evals lifecycle on loopback TLS."""
from contextlib import ExitStack
import json
from pathlib import Path
import ssl
import subprocess
import sys
import time
from urllib.parse import urlsplit


def scenario(call, counts, base, wait=time.sleep):
    """Check typed SDK values live, or decoded wire values during evidence replay."""
    expected = counts['required_inference_or_application_service']
    excluded = counts['excluded_platform_management_by_user']
    assert type(expected) is int and type(excluded) is int and expected != excluded
    definition = call('create', name='Project scope review', data_source_config={
        'type': 'custom', 'item_schema': {'type': 'object', 'properties': {
            'expected': {'type': 'integer'}}, 'required': ['expected']}},
        testing_criteria=[{'type':'string_check', 'name':'Published count',
                           'input':'{{sample.output_text}}', 'operation':'eq',
                           'reference':'{{item.expected}}'}])
    eid = definition['id']
    assert eid.startswith('eval_') and definition['object'] == 'eval'
    assert call('retrieve', eid) == definition
    call('retrieve', eid, tenant='peer', missing=True)
    changed = call('update', eid, name='Reviewed scope', metadata={'goal':'G00'})
    assert changed == dict(definition, name='Reviewed scope', metadata={'goal':'G00'})
    assert changed in call('list', limit=10)['data']
    rows = [{'item':{'expected':expected}, 'sample':{'output_text':str(expected)}},
            {'item':{'expected':excluded}, 'sample':{'output_text':str(excluded + 1)}}]

    def submit(name, rows):
        return call('runs.create', eid, name=name, data_source={'type':'jsonl', 'source':{
            'type':'file_content', 'content':rows}})

    started = submit('Positive and negative controls', rows)
    rid = started['id']
    parent = {'eval_id':eid}
    url = base + '/evals/' + eid + '/runs/' + rid + '/report'
    assert started['eval_id'] == eid and started['status'] == 'queued' and started['report_url'] == url
    for _ in range(10):
        report = call('runs.retrieve', rid, **parent)
        assert report['id'] == rid and report['eval_id'] == eid and report['report_url'] == url
        if report['status'] not in ('queued', 'in_progress'):
            break
        wait(0.4)
    assert report['status'] == 'completed' and report['error'] is None
    assert report['result_counts'] == {'total':2, 'passed':1, 'failed':1, 'errored':0}
    assert report in call('runs.list', eid, status='completed', limit=5)['data']
    first = call('runs.output_items.list', rid, **parent, limit=1)
    item, = first['data']
    assert first['has_more'] is True and first['last_id'] == first['first_id'] == item['id']
    assert call('runs.output_items.retrieve', item['id'], **parent, run_id=rid) == item
    second = call('runs.output_items.next_page', rid, **parent, limit=1, after=item['id'])
    other, = second['data']
    assert second['has_more'] is False and item['id'] != other['id']
    for obj, row, status, score in zip((item, other), rows, ('pass','fail'), (1,0), strict=True):
        assert (obj['eval_id'], obj['run_id'], obj['status']) == (eid,rid,status)
        assert obj['datasource_item'] == row['item']
        assert obj['sample']['output'][0]['content'] == row['sample']['output_text']
        assert [result['score'] for result in obj['results']] == [score]
    # Cancelling a second, longer run exercises each client's native cancel URL.
    pending = submit('Cancellation control', rows * 32)
    cancel_id = pending['id']
    assert cancel_id != rid and pending['status'] == 'queued'
    canceled = call('runs.cancel', cancel_id, **parent)
    assert canceled['id'] == cancel_id and canceled['eval_id'] == eid and canceled['status'] == 'canceled'
    assert call('runs.retrieve', cancel_id, **parent) == canceled
    call('runs.retrieve', rid, **parent, tenant='peer', missing=True)
    assert call('runs.delete', rid, **parent) == {'run_id':rid,'object':'eval.run.deleted','deleted':True}
    call('runs.retrieve', rid, **parent, missing=True)
    assert call('delete', eid) == {'eval_id':eid,'object':'eval.deleted','deleted':True}
    call('retrieve', eid, missing=True)
    return dict(evaluation=eid, run=rid, canceled=cancel_id, outputs=[item['id'], other['id']])


def python_client(config, stack):
    import openai
    assert openai.__version__ == config['version']
    wire = []
    reader_types = {}
    if config.get('strict_reader'):
        from tools.serve_responses.eval_client import EvalDefinition, EvalOutputItem, EvalPage, EvalRun
        reader_types = {
            'create': EvalDefinition, 'retrieve': EvalDefinition, 'update': EvalDefinition,
            'list': EvalPage[EvalDefinition], 'runs.create': EvalRun, 'runs.cancel': EvalRun,
            'runs.retrieve': EvalRun, 'runs.list': EvalPage[EvalRun],
            'runs.output_items.retrieve': EvalOutputItem, 'runs.output_items.list': EvalPage[EvalOutputItem],
        }

    def capture(response):
        request = response.request
        origin = urlsplit(config['base'])
        assert (request.url.scheme, request.url.host, request.url.port) == (origin.scheme, origin.hostname, origin.port)
        mime = response.headers['content-type'].split(';')[0]
        assert mime == 'application/json'
        wire.append(dict(method=request.method, path=request.url.path, query=request.url.query.decode('ascii'),
                         mime=mime, trace=response.headers['x-request-id'], status=response.status_code,
                         reply=json.loads(response.read())))

    context = ssl.create_default_context(cafile=config['certificate'])
    apis = {}
    for tenant in ('owner','peer'):
        http = openai.DefaultHttpxClient(verify=context, trust_env=False, event_hooks={'response':[capture]})
        apis[tenant] = stack.enter_context(openai.OpenAI(api_key=config[tenant], base_url=config['base'],
                    http_client=http, timeout=30, max_retries=0,
                    _strict_response_validation=bool(reader_types))).evals

    output_page = None

    def dispatch(op, args, params, tenant):
        nonlocal output_page
        if op == 'runs.output_items.next_page':
            assert output_page.has_next_page()
            result = output_page.get_next_page()
            assert not result.has_next_page() and len(wire) == 1
            return result.model_dump(exclude_unset=True), wire.pop()
        parts = op.split('.')
        resource = apis[tenant]
        for name in parts[:-1]:
            resource = getattr(resource, name)
        try:
            if op in reader_types:
                raw = getattr(resource.with_raw_response, parts[-1])(*args, **params)
                result = raw.parse(to=reader_types[op])
            else:
                result = getattr(resource, parts[-1])(*args, **params)
            if op == 'runs.output_items.list':
                output_page = result
            parsed = result.model_dump(exclude_unset=True)
        except openai.NotFoundError:
            parsed = None
        assert len(wire) == 1
        return parsed, wire.pop()

    return dispatch


def node_client(config, package, stack):
    proc = stack.enter_context(subprocess.Popen(
        ['node', Path(__file__).with_suffix('.mjs'), package], stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, text=True))
    stack.callback(proc.stdin.close)

    def exchange(msg):
        proc.stdin.write(json.dumps(msg) + '\n')
        proc.stdin.flush()
        line = proc.stdout.readline()
        if not line:
            raise RuntimeError('Node Evals SDK exited without a response')
        return json.loads(line)

    assert exchange(config)['version'] == config['version']

    def dispatch(op, args, params, tenant):
        result = exchange(dict(op=op,args=args,params=params,tenant=tenant))
        return result['parsed'], result['wire']

    return dispatch


def main():
    config = json.load(sys.stdin)
    base = urlsplit(config['base'])
    assert base.scheme == 'https' and base.hostname == '127.0.0.1' and base.path == '/v1'
    node = len(sys.argv) == 2
    sdk = ('node-' if node else 'python-') + config['version']
    requests = []
    with ExitStack() as stack:
        dispatch = node_client(config, sys.argv[1], stack) if node else python_client(config, stack)

        def call(op, *args, tenant='owner', missing=False, **params):
            assert len(requests) < 30
            parsed, wire = dispatch(op, args, params, tenant)
            requests.append(dict(wire, tenant=tenant))
            assert wire['trace'] and wire['mime'] == 'application/json'
            if missing:
                assert parsed is None and wire['status'] == 404 and wire['reply']['error']['code']
                return
            assert 200 <= wire['status'] < 300 and isinstance(parsed, dict)
            return parsed

        ids = scenario(call, config['counts'], config['base'])
    print(json.dumps(dict(sdk=sdk, base=config['base'], ids=ids, requests=requests)))


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    main()
