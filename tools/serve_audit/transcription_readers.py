"""Read JSON and SSE using the selected stock Python SDK."""
import json
from pathlib import Path
import ssl
import sys
import openai

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_audio.client import read_audio
from tools.serve_responses.write_client import single_write_client

plan = json.load(sys.stdin)
assert plan['sdk'] == 'python-' + openai.__version__
requests = []
def record(r):
    requests.append(dict(method=r.request.method,path=r.request.url.path,
                         status=r.status_code,trace=r.headers.get('x-request-id')))
def dump(value):
    return value.model_dump(mode='json', exclude_unset=True)
with openai.DefaultHttpxClient(verify=ssl.create_default_context(cafile=plan['ca']),
                               timeout=90,trust_env=False,event_hooks={'response':[record]}) as transport:
    with openai.OpenAI(base_url=plan['base'],api_key=plan['key'],http_client=transport,
                       timeout=90,max_retries=0) as client:
        with Path(plan['audio']).open('rb') as audio:
            body = dict(plan['request'], file=('mixed.wav', audio, 'audio/wav'))
            reply = single_write_client(client).audio.transcriptions.with_raw_response.create(**body)
            checked = read_audio(reply, 'transcriptions', body)
            unary = dump(reply.parse())
            assert unary == checked
        with Path(plan['audio']).open('rb') as audio:
            body = dict(plan['request'], stream=True, file=('mixed.wav', audio, 'audio/wav'))
            reply = single_write_client(client).audio.transcriptions.with_raw_response.create(**body)
            try:
                reply.http_response.read()
                checked = read_audio(reply, 'transcriptions', body)
                with reply.parse() as stream:
                    events = [dump(event) for event in stream]
                assert events[-1] == checked
            finally:
                reply.http_response.close()
print(json.dumps(dict(sdk=plan['sdk'],requests=requests,unary=unary,events=events)))
