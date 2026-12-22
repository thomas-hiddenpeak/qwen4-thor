"""Exercise synchronous and asynchronous SSE recovery over an isolated transport."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tools.serve_responses import stream_client as reader
cases = json.load(sys.stdin)


CAPS = dict(responses=dict(creation_receipt=dict(
    header='Idempotency-Key', requires_store=True, lookup_field='q4t_replay_only',
    lookup_value=True, recovery='retrieve_original_resource_or_stream',
    missing_receipt='stored_write_outcome_unknown')))


async def run(sync):
    def send(req):
        calls.append(req.method)
        assert req.url.host=='q4t.invalid' and req.headers['x-stainless-retry-count']=='0'
        expected = {'beta':'true'} if row['beta'] else {}
        if method in ('lookup','known'):
            assert req.method=='POST' and req.url.path=='/v1/responses'
            assert req.headers['idempotency-key']=='saved' and json.loads(req.content)==dict(
                original['request'],q4t_replay_only=True)
        else:
            assert req.method=='GET' and req.url.path=='/v1/responses/'+row['id']
            assert not req.content and 'idempotency-key' not in req.headers
            expected.update(stream='true')
            if method=='resume':
                expected['starting_after']='0'
        assert sorted(req.url.params.multi_items())==sorted(expected.items()), (name,req.url)
        wire = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in row['events'])
        return httpx.Response(200,content=wire.encode(),headers={'content-type':'text/event-stream'})

    http = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(send),trust_env=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture',base_url='https://q4t.invalid/v1',http_client=http,max_retries=2)
    suffix = '' if sync else '_async'
    results = {}
    try:
        for name,row in cases.items():
            original = deepcopy(row)
            method = row['method']
            params = dict(beta=row['beta'],tool_history=row['history'])
            calls = []
            cursor = None
            if method in ('lookup','known'):
                params.update(key='saved',capabilities=CAPS)
                if method=='known':
                    params.update(response_id=row['id'])
                action = 'recover'
            else:
                cursor = reader.ResponseStreamCursor(row['id'],0)
                params.update(cursor=cursor)
                if row['observed'] is not None:
                    params.update(observed=row['observed'])
                action = method
            try:
                reply = getattr(reader,action+'_stored_response'+suffix)(sdk,row['request'],**params)
                result = reply if sync else await reply
            except reader.ResponseStreamProtocolError as exc:
                outcome = [str(exc),exc.response_id]
            else:
                data = result if isinstance(result,dict) else vars(result)
                assert data['status']=='completed'
                outcome = [data['status'],data['id']]
            assert original==row
            saved = [cursor.response_id,cursor.sequence_number,cursor.terminal] if cursor is not None else None
            results[name] = [calls,outcome,saved]
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


print(json.dumps(dict(tag='python-'+openai.__version__,sync=asyncio.run(run(True)),asynchronous=asyncio.run(run(False)))))
