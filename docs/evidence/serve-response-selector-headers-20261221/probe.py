"""Capture only mock transport requests from real Python SDKs."""
import asyncio
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import compact_client as compact
import stream_client as reader
import write_client as writer

rows = json.load(sys.stdin)


async def run(sync):
    results = {}
    suffix = '' if sync else '_async'

    def capture(req):
        assert req.url.host == 'fixture.invalid' and not req.url.fragment
        assert req.headers.get('x-project') == 'original'
        raw = json.loads(req.content) if req.content else {}
        sent.append([req.method, req.url.path, sorted(req.url.params.multi_items()),
                     req.headers.get_list('openai-beta'), req.headers.get('x-stainless-retry-count'),
                     req.headers.get('idempotency-key'), raw.get('q4t_replay_only')])
        return httpx.Response(404, json={'error': {'message': 'fixture'}})

    for mode in ('clean', 'sdk', 'transport'):
        header = {'oPeNaI-bETa':'responses_multi_agent=v1'}
        transport = (httpx.Client if sync else httpx.AsyncClient)(
            transport=httpx.MockTransport(capture), trust_env=False,
            headers=header if mode=='transport' else {})
        client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
            api_key='fixture', http_client=transport, base_url='https://fixture.invalid/gateway/v1',
            default_headers={'X-Project':'original', **(header if mode=='sdk' else {})}, max_retries=2)
        try:
            for row in rows:
                action, beta, multi = row['action'], row['beta'], row['multi']
                args = dict(beta=beta, multi_agent=multi)
                request, rid, sent = row['body'], row['id'], []
                try:
                    if action in ('recover','stream'):
                        call = getattr(reader, 'recover_stored_response'+suffix)(
                            client, request, key='sample', capabilities=row['capabilities'], **args)
                    elif action=='retrieve':
                        call = getattr(reader, 'retrieve_stored_response'+suffix)(
                            client, request, response_id=rid, **args)
                    elif action=='resume':
                        call = getattr(reader, 'resume_stored_response'+suffix)(
                            client, request, cursor=reader.ResponseStreamCursor(rid, 0), **args)
                    elif action=='cancel':
                        call = getattr(reader, 'cancel_background_response'+suffix)(
                            client, request, response_id=rid, **args)
                    elif action=='items':
                        call = getattr(writer, 'read_response_input_page'+suffix)(client, rid, **args)
                    elif action=='delete':
                        call = getattr(writer, 'delete_response_once'+suffix)(
                            client, row['target'], multi_agent=multi)
                    elif action=='count':
                        call = getattr(writer, 'count_response_input_tokens'+suffix)(client, request, beta=beta)
                    elif action=='compact':
                        call = getattr(compact, 'compact_window'+suffix)(client, request, beta=beta)
                    else:
                        assert action=='create'
                        view = writer.single_write_client(client)
                        headers = header if multi else {}
                        if beta and hasattr(view.beta, 'responses'):
                            call = view.beta.responses.create(**request, extra_headers=headers)
                        elif beta:
                            call = view.post('/responses?beta=true', cast_to=object, body=request,
                                             options={'headers':headers})
                        else:
                            call = view.responses.create(**request, extra_headers=headers)
                    if not sync:
                        await call
                    raise AssertionError('Expected an HTTP error or selector conflict')
                except openai.NotFoundError:
                    assert len(sent)==1
                except ValueError as exc:
                    assert not sent and 'OpenAI-Beta' in str(exc), (row['name'], repr(exc))
                assert client.max_retries==2
                assert ('oPeNaI-bETa' in client._custom_headers)==(mode=='sdk')
                assert ('openai-beta' in transport.headers)==(mode=='transport')
                results[mode+'/'+row['name']] = sent
        finally:
            if sync:
                client.close()
            else:
                await client.close()
    return results


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), async_=asyncio.run(run(False)))))
