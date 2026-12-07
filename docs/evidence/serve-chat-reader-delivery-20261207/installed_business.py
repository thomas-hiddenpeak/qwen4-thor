"""Exercise a packaged Chat client against its selected managed service."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

import openai

if openai.__version__.startswith('3.'):
    import httpx2 as transport
else:
    import httpx as transport


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def run(bundle, repo, out, offline):
    engine = bundle / 'engine'
    client_root = engine / 'clients'
    pins = read(engine / 'manifest.json')['chat_sdk_readers']
    sys.path.insert(0, str(client_root))
    from tools.examples import chat_client
    for module in (chat_client, chat_client.deadline_http):
        member = module.__name__.replace('.', '/') + '.py'
        assert Path(module.__file__).resolve() == client_root / member
        assert digest(client_root / member) == pins[member]

    # The two read-only business tools and actual reference documents belong to the application.
    sys.path.append(str(repo))
    from tools.examples import project_records
    assert Path(project_records.__file__).resolve() == repo / 'tools/examples/project_records.py'
    fixture = repo / 'docs/evidence/serve-custom-tools-20261108/business-03'
    body = read(fixture / 'mixed.request.json')
    configured = read(engine / 'manifest.json')['settings']['profile']
    body['max_completion_tokens'] = min(configured['max_tokens'], body['max_completion_tokens'])
    policy = read(bundle / 'gateway-policy.json')
    assert policy['listen_host'] == '127.0.0.1'
    uri = 'http://127.0.0.1:' + str(policy['listen_port']) + '/v1'
    key = next(c['api_key'] for c in policy['clients'] if c['id'] == 'alpha')
    traces = []
    if offline:
        def respond(req):
            assert req.method == 'POST' and req.url.path == '/v1/chat/completions'
            assert len(traces) == 1 and traces[0]['id'] == req.headers['x-request-id']
            return transport.Response(200, content=(fixture / 'mixed.wire').read_bytes(),
                headers={'content-type':'text/event-stream','x-request-id':req.headers['x-request-id']})
        client = transport.Client(transport=transport.MockTransport(respond))
    else:
        client = transport.Client(trust_env=False, timeout=90)

    with openai.OpenAI(api_key=key, base_url=uri, http_client=client, max_retries=0,
                       timeout=90, _strict_response_validation=True) as sdk:
        def post(label, payload):
            import uuid
            trace = {'id':'chat-dist-' + uuid.uuid4().hex, 'operation':label}
            traces.append(trace)
            wire = out / (label + '.wire')
            (out / (label + '.request.json')).write_text(json.dumps(payload, ensure_ascii=False))
            extras = {k:v for k,v in payload.items() if k not in ('model','messages','stream')}
            with sdk.chat.completions.with_streaming_response.create(model=payload['model'],
                    messages=payload['messages'], stream=True, extra_body=extras,
                    extra_headers={'X-Request-Id':trace['id']}) as response:
                assert response.status_code == 200 and response.headers['x-request-id'] == trace['id']
                assert response.headers['content-type'].split(';')[0] == 'text/event-stream'
                with wire.open('xb') as capture:
                    complete = chat_client.read_sse_chunks(response.iter_bytes(chunk_size=13), sink=capture.write)
            trace.update(status=200, sha256=digest(wire), finish=complete.finish_reason, usage=complete.usage)
            assert complete.usage['completion_tokens'] > 0
            return complete

        mixed = post('mixed', body)
        assert mixed.finish_reason == 'tool_calls'
        plans = chat_client.prepare_tool_calls(mixed, project_records.VALIDATORS,
                                               custom_validators=project_records.CUSTOM_VALIDATORS)
        assert len(plans)==2 and {plan.name for plan in plans}=={'read_project_record','read_project_record_regex'}
        records = project_records.ProjectRecords(repo)
        results = {}
        docs = {}
        for plan in plans:
            if plan.name == 'read_project_record_regex':
                assert plan.input == 'READ docs/MODEL.md 1 16'
                name = 'docs/MODEL.md'
            else:
                assert plan.arguments == {'path':'docs/ARCHITECTURE.md','start_line':1,'line_count':8}
                name = 'docs/ARCHITECTURE.md'
            item = records.execute(plan)
            assert item['ok'] and item['source']['path']==name and item['source']['sha256']==digest(repo/name)
            prefix = item['source']['sha256'][:8]
            docs[name] = prefix
            results[plan.call_id] = json.dumps(dict(item, sha256_prefix=prefix), ensure_ascii=False)
        assert len(set(docs.values()))==2
        proof = dict(sdk=openai.__version__, installed=pins, calls=len(plans), documents=docs,
                     mixed_request=digest(fixture/'mixed.request.json'), traces=traces, fixture_only=offline)
        if not offline:
            history = chat_client.append_tool_results(body['messages'], mixed, results)
            history.append({'role':'user','content':'Return the two literal sha256_prefix values supplied by the tool results. Separate them with a space. Do not call another tool.'})
            follow=dict(body, messages=history, tool_choice='none', max_completion_tokens=min(100,configured['max_tokens']))
            answer=post('receipts',follow)
            text=answer.message['content']
            assert answer.finish_reason=='stop' and not answer.message.get('tool_calls')
            assert isinstance(text,str) and all(value in text.lower() for value in docs.values()), (text, docs)
            proof['actual_answer']=text
    (out/'client.json').write_text(json.dumps(proof,indent=2,ensure_ascii=False)+'\n')
    print('fixture' if offline else 'actual managed service', len(traces), 'requests;', len(docs), 'project documents')


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('bundle',type=Path)
    ap.add_argument('repo',type=Path)
    ap.add_argument('out',type=Path)
    ap.add_argument('--fixture-only',action='store_true')
    args=ap.parse_args()
    os.umask(0o077)
    args.out.mkdir(mode=0o700,parents=True,exist_ok=False)
    run(args.bundle.resolve(strict=True),args.repo.resolve(strict=True),args.out.resolve(strict=True),args.fixture_only)
