"""Submit the original WAV through the selected official Python SDK and retain the exchange."""
import hashlib
import json
from email import policy
from email.parser import BytesParser
from pathlib import Path
import ssl
import sys
from urllib.parse import urlsplit

import openai

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_audio.client import read_audio
from tools.serve_responses.write_client import single_write_client


def fields(request):
    body = request.read()
    header = request.headers['content-type']
    form = BytesParser(policy=policy.default).parsebytes(('Content-Type: ' + header + '\r\n\r\n').encode() + body)
    values = {}
    assert form.is_multipart() and len(body) < (1 << 20)
    for item in form.iter_parts():
        name = item.get_param('name', header='content-disposition')
        assert name not in values
        data = item.get_payload(decode=True)
        if item.get_filename() is not None:
            assert name == 'file' and item.get_content_type() == 'audio/wav'
            values[name] = dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        else:
            values[name] = data.decode()
    return values


def run(plan):
    assert plan['sdk'] == 'python-' + openai.__version__
    endpoint = urlsplit(plan['base'])
    assert endpoint.scheme == 'https' and endpoint.hostname == '127.0.0.1' and endpoint.path == '/v1'
    clip = Path(plan['audio']).read_bytes()
    exchanges = []
    def sending(request):
        assert request.url.host == endpoint.hostname and request.url.port == endpoint.port
        exchanges.append(dict(method=request.method, path=request.url.path, query=request.url.query.decode(),
                              form=fields(request)))
    def received(response):
        body = response.read()
        assert len(body) < 32768
        exchanges[-1].update(status=response.status_code,trace=response.headers['x-request-id'],
            content_type=response.headers['content-type'], response=body.decode(), reply_sha256=hashlib.sha256(body).hexdigest())
    hooks = {'request': [sending], 'response': [received]}
    transport = openai.DefaultHttpxClient(verify=ssl.create_default_context(cafile=plan['ca']),
                                           trust_env=False,event_hooks=hooks)
    with openai.OpenAI(base_url=plan['base'], api_key=plan['key'], http_client=transport, max_retries=0, timeout=90) as client:
        for request in plan['requests']:
            try:
                body = dict(request, file=('speech.wav',clip,'audio/wav'))
                reply = single_write_client(client).audio.translations.with_raw_response.create(**body)
                checked = read_audio(reply, 'translations', body)
                value = reply.parse()
                exchanges[-1]['parsed'] = value if isinstance(value, str) else value.model_dump(mode='json',exclude_unset=True)
                assert exchanges[-1]['parsed'] == checked
            except openai.APIStatusError as exc:
                exchanges[-1]['error'] = dict(status=exc.status_code, code=exc.code)
    return dict(sdk=plan['sdk'], rows=exchanges)


if __name__ == '__main__':
    print(json.dumps(run(json.load(sys.stdin)),ensure_ascii=False))
