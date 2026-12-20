"""Replay native compact responses and compare the exact continuation sent to an offline SDK transport."""
import asyncio
import gzip
import hashlib
import importlib
import json
from pathlib import Path
import sys

import openai
from pydantic import ValidationError

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]/'tools/serve_responses'))
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from compact_client import CompactWindow
from write_client import single_write_client

http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
wire = json.loads(gzip.decompress((HERE/'https.json.gz').read_bytes()))['wire']


def digest(raw):
    return hashlib.sha256(json.dumps(raw, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


async def test(sync):
    seen = []
    results = {}

    def dispatch(request):
        assert request.url.host == 'q4t.invalid' and request.method == 'POST'
        body = json.loads(request.content)
        path = request.url.raw_path.decode()
        name = tag if not seen else tag+'_resume'
        assert path == ('/v1'+target if not seen else '/v1/responses') and len(seen) < 2
        assert digest(body) == digest(json.loads(wire[name+'.request']))
        seen.append([path, digest(body)])
        return http.Response(200, content=wire[name+'.wire'], headers={'content-type': 'application/json'})

    transport = (http.Client if sync else http.AsyncClient)(transport=http.MockTransport(dispatch), trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture', base_url='https://q4t.invalid/v1', http_client=transport, max_retries=0)
    try:
        for tag, suffix in [('standard', ''), ('beta', '?beta=true')]:
            target = '/responses/compact'+suffix
            seen.clear()
            send = single_write_client(client).post(target, cast_to=object, body=json.loads(wire[tag+'.request']))
            data = send if sync else await send
            try:
                parsed = CompactWindow.model_validate(data, strict=True)
            except ValidationError as exc:
                missing = [e['loc'][-2] for e in exc.errors()
                           if e['type'] == 'missing' and e['loc'][-1] == 'status'
                           and e['loc'][-2].startswith('custom_tool_call')]
                assert missing == ['custom_tool_call', 'custom_tool_call_output']
                restored = [dict(i, status='completed') if i['type'] in missing else i
                            for i in data['output']]
                CompactWindow.model_validate(dict(data, output=restored), strict=True)
                results[tag] = dict(calls=seen.copy(), missing=missing)
                continue
            output = parsed.to_dict()
            assert digest(output) == digest(data)
            body = json.loads(wire[tag+'_resume.request'])
            body['input'] = output['output'] + ([] if suffix else [body['input'][-1]])
            send = single_write_client(client).responses.create(**body)
            answer = send if sync else await send
            results[tag] = dict(calls=seen.copy(), answer=answer.output_text.strip())
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(test(True)), async_=asyncio.run(test(False)))))
