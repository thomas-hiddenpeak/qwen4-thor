"""Issue one read per operation through the installed Python SDK's mock transport."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1])))
from tools.serve_responses import stream_client as reader


def project(value):
    usage = value.usage
    error, limit = value.error, value.incomplete_details
    return dict(id=value.id, state=value.status,
                error=None if error is None else [error.code, error.type, error.message],
                limit=limit.reason if limit is not None else None,
                tokens=[usage.input_tokens, usage.output_tokens, usage.total_tokens])


async def read(inputs, sync):
    def get(req):
        assert req.method == 'GET' and not req.content and req.url.host == 'q4t.invalid'
        assert not req.headers.get_list('openai-beta') and not calls
        content = row[step].encode()
        calls.append(dict(method=req.method, path=req.url.path, query=sorted(req.url.params.multi_items()),
                          retry=req.headers['x-stainless-retry-count'], sha256=sha256(content).hexdigest()))
        kind = 'application/json' if step == 'lookup' else 'text/event-stream'
        return httpx.Response(row.get('status', 200), content=content, headers={'content-type':kind})

    transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(get), trust_env=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(api_key='fixture', base_url='https://q4t.invalid/v1',
                                                        http_client=transport, max_retries=0)
    results = {}
    try:
        for name, row in inputs.items():
            rid, request, beta = row['rid'], row['request'], row['beta']
            original = json.dumps(request)
            cursor = reader.ResponseStreamCursor(rid, row['last'] - 1) if 'last' in row else None
            named = getattr(getattr(sdk, 'beta', None), 'responses', None) is not None
            access = 'resource_query' if beta and not named else 'resource'
            observed = None
            series = results[name] = []
            for step, method in [('lookup','retrieve'), ('resume','resume'), ('replay','replay')]:
                calls = []
                options = dict(response_id=rid) if step == 'lookup' else dict(cursor=cursor)
                if step == 'replay':
                    options['observed'] = observed
                read_one = getattr(reader, method + '_stored_response' + ('' if sync else '_async'))
                try:
                    value = read_one(sdk, request, beta=beta, **options)
                    if not sync:
                        value = await value
                except openai.NotFoundError as exc:
                    assert cursor is None and step == 'lookup' and json.dumps(request) == original
                    call, = calls
                    result = dict(exc.body, status=exc.status_code, exception=type(exc).__name__)
                    series.append(dict(step=step, call=call, result=result, access=access, cursor=None))
                    break
                assert cursor is not None
                if step == 'lookup':
                    observed = value
                assert project(value) == project(observed) and json.dumps(request) == original
                call, = calls
                assert cursor.response_id == rid
                series.append(dict(step=step, call=call, result=project(value),
                                   access=access,
                                   cursor=[cursor.sequence_number, cursor.terminal]))
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


inputs = json.load(sys.stdin)
print(json.dumps(dict(sdk='python-'+openai.__version__, sync=asyncio.run(read(inputs, True)),
                      asynchronous=asyncio.run(read(inputs, False)))))
