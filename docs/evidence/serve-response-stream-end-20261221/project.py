"""Exercise a real SDK over local in-memory transport and the project receipt store."""
import asyncio
from contextlib import AsyncExitStack
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import socket
import sys
import tempfile
from unittest.mock import patch

import openai
if openai.__version__.startswith('3.'):
    import httpx2 as httpx
else:
    import httpx

sys.path.insert(0,str(Path.cwd()))
from tools.examples.test_response_project_receipt import RecordedResponses, lookup


async def exercise(asynchronous, beta, fault):
    rec = RecordedResponses()
    rec.structured()
    methods = []

    def handle(req):
        assert req.url.host == 'q4t.invalid' and req.url.query == (b'beta=true' if beta else b'')
        assert req.headers['x-stainless-retry-count'] == '0'
        methods.append(req.method)
        if req.method == 'GET':
            assert req.url.path == '/v1/responses/'+rec.answer['id']
            return httpx.Response(200,json=rec.answer)
        assert req.method == 'POST' and req.url.path == '/v1/responses'
        body = json.loads(req.content)
        assert 'q4t_replay_only' not in body
        data = rec.create(extra_body=body,extra_headers={'Idempotency-Key':req.headers['Idempotency-Key']},
                          stream=body['stream'])
        if not body['stream']:
            return httpx.Response(200,json=data)
        assert body['text']['format']['schema'] == body['tools'][0]['output_schema']
        output, = body['input']
        assert output['call_id'] == rec.call['output'][0]['call_id']
        assert json.loads(output['output']) == dict(publication_revision=792)
        with data as frames:
            raw = ''.join(f"event: {row['type']}\r\ndata: {json.dumps(row)}\r\n\r\n" for row in frames)
        raw += 'data: [DONE]\n\n: ping\n\n'
        if fault:
            raw += 'event: error\ndata: {"type":"error","message":"late"}\n\n'
        return httpx.Response(200,content=raw.encode(),headers={'content-type':'text/event-stream'})

    async with AsyncExitStack() as pool:
        tmp = pool.enter_context(tempfile.TemporaryDirectory())
        directory = Path(tmp)/'operation'
        config = dict(transport=httpx.MockTransport(handle),trust_env=False)
        if asynchronous:
            http = await pool.enter_async_context(httpx.AsyncClient(**config))
            client = openai.AsyncOpenAI
        else:
            http = pool.enter_context(httpx.Client(**config))
            client = openai.OpenAI
        api = client(api_key=rec.api_key,base_url=rec.base_url,http_client=http)
        reads = pool.enter_context(patch.object(lookup,'_read_revision',wraps=lookup._read_revision))

        async def run(action='resume'):
            job = lookup.ResponsesReleaseLookup(directory,api,beta=beta,structured=True,**rec.options)
            if asynchronous:
                return await getattr(job,action+'_async')(capabilities=rec.caps)
            return getattr(job,action)(capabilities=rec.caps)

        try:
            answer = await run('start')
            outcome = 'completed'
        except lookup.responses.ResponseStreamProtocolError as exc:
            outcome = lookup.release_lookup_error_code(exc)
        assert methods == ['POST','POST'] and reads.call_count == 1
        final = (directory/'final').exists()
        result = (directory/'result').read_bytes()
        assert final == (outcome == 'completed')
        if not final:
            answer = await run()
        assert answer['publication_revision'] == 792 and await run() == answer
        assert (directory/'result').read_bytes() == result and reads.call_count == 1
        assert methods == ['POST','POST'] + ([] if final else ['GET'])
        return dict(asynchronous=asynchronous,beta=beta,fault=fault,first=outcome,final_at_first=final,
                    methods=methods,reads=reads.call_count,revision=answer['publication_revision'])


async def main(work):
    result = dict(version=openai.__version__)
    for version in ('old','new'):
        path = work/version/'tools/serve_responses/stream_client.py'
        proof = json.loads((Path(__file__).parent/'readback.json' if version=='new' else
            Path(__file__).parent.parent/'serve-chat-media-fields-20261220/readback.json').read_bytes())
        assert sha256(path.read_bytes()).hexdigest() == proof['files']['tools/serve_responses/stream_client.py']
        spec = importlib.util.spec_from_file_location('reader_'+version,path)
        reader = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = reader
        spec.loader.exec_module(reader)
        with patch.object(socket.socket,'connect',side_effect=AssertionError('offline only')), \
                patch.object(lookup,'responses',reader):
            result[version] = [await exercise(mode,beta,fault) for mode in (False,True)
                               for beta in (False,True) for fault in (False,True)]
    print(json.dumps(result))


if __name__ == '__main__':
    asyncio.run(main(Path(sys.argv[1])))
