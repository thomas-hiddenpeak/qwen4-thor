"""Check synchronous and asynchronous SDK calls without opening connections."""
import asyncio
from copy import deepcopy
import importlib
import json
from pathlib import Path
import sys
import openai

http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
sys.path.insert(0, str(Path(sys.argv[1])/'tools/serve_responses'))
import eval_client as api
fixture = json.load(sys.stdin)


async def exercise(sync):
    sent, results = [], {}

    def dispatch(req):
        assert req.url.host == 'q4t.invalid'
        sent.append([req.method, req.url.raw_path.decode(), req.headers.get('x-stainless-retry-count'),
                     req.headers.get('idempotency-key'), json.loads(req.content)])
        if row['status'] == 'lost':
            raise http.ReadError('lost response', request=req)
        raw = row['raw'].encode().replace(b'@bad@', b'\xff')
        return http.Response(row['status'], stream=http.ByteStream(raw), headers={
            'content-type':'application/json', 'location':'/elsewhere', 'x-should-retry':'true', **row['headers']})

    transport = (http.Client if sync else http.AsyncClient)(
        transport=http.MockTransport(dispatch), follow_redirects=True, trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture', base_url='https://q4t.invalid/v1', http_client=transport, max_retries=2)
    try:
        for row in fixture['rows']:
            sent.clear()
            original = deepcopy(row['request'])
            try:
                call = api.recover_eval_write if sync else api.recover_eval_write_async
                reply = call(client, row['target'], original, key=row['key'], capabilities=fixture['capabilities'])
                value = reply if sync else await reply
                if row['result'] == 'ok':
                    assert isinstance(value, api.EvalRun if row['target'].endswith('/runs') else api.EvalDefinition)
                    assert value.to_dict() == row['reply']
                verdict = 'ok'
            except openai.APIStatusError as exc:
                assert exc.status_code == row['status'] and exc.response.json() == json.loads(row['raw'])
                verdict = str(exc.status_code)
            except openai.APIConnectionError:
                verdict = 'lost'
            except ValueError:
                verdict = 'reject'
            assert original == row['request'] and client.max_retries == 2 and transport.follow_redirects
            assert len(sent) == 1
            results[row['name']] = [sent[0], verdict]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


async def main():
    print(json.dumps(dict(version=openai.__version__, sync=await exercise(True), async_=await exercise(False))))


asyncio.run(main())
