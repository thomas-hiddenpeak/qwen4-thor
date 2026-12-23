"""Send character uploads and scoped reads with the installed OpenAI Python SDK."""
from contextlib import ExitStack
from email import policy
from email.parser import BytesParser
import hashlib
import json
from pathlib import Path
import ssl
import sys
from typing import Any
from urllib.parse import urlsplit

import openai


def describe_form(content_type, body):
    message = BytesParser(policy=policy.default).parsebytes(
        ('Content-Type: ' + content_type + '\r\n\r\n').encode() + body)
    assert message.is_multipart() and len(body) < 128 * 1024
    form = {}
    for item in message.iter_parts():
        name = item.get_param('name', header='content-disposition')
        data = item.get_payload(decode=True)
        assert name not in form
        if name == 'video':
            form[name] = dict(filename=item.get_filename(), mime=item.get_content_type(),
                              bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        else:
            assert name == 'name' and item.get_filename() is None
            form[name] = data.decode('utf-8')
    return form


def run(plan):
    assert plan['sdk'] == 'python-' + openai.__version__
    origin = urlsplit(plan['base'])
    assert (origin.scheme,origin.hostname,origin.path) == ('https','127.0.0.1','/v1')
    assert origin.port and not any((origin.username,origin.password,origin.query,origin.fragment))
    clip = Path(plan['clip']).read_bytes()
    assert hashlib.sha256(clip).hexdigest() == plan['clip_sha256']
    rows = []
    def buffer_upload(request):
        # Streamed multipart bodies must be read before httpx consumes them.
        # read() replaces the stream with a replayable ByteStream.
        assert (request.url.host, request.url.port) == (origin.hostname, origin.port)
        assert len(request.read()) < 128 * 1024

    def receive(role):
        def capture(response):
            request = response.request
            assert (request.url.host,request.url.port) == (origin.hostname,origin.port)
            assert request.headers['authorization'] == 'Bearer '+plan[role]
            body = request.read()
            raw = response.read()
            assert len(raw)<65536
            form = describe_form(request.headers['content-type'],body) if request.method=='POST' else None
            assert form or body == b''
            rows.append(dict(role=role,method=request.method,path=request.url.path,query=request.url.query.decode(),
                sdk_language=request.headers.get('x-stainless-lang'),sdk_version=request.headers.get('x-stainless-package-version'),
                form=form,request_bytes=len(body),request_sha256=hashlib.sha256(body).hexdigest(),status=response.status_code,
                trace=response.headers['x-request-id'],mime=response.headers['content-type'].split(';')[0],
                reply=json.loads(raw),reply_sha256=hashlib.sha256(raw).hexdigest()))
        return capture
    def invoke(api, op, *, name=None, data=None, identifier=None):
        mode = 'resource'
        before = len(rows)
        try:
            if op == 'create':
                file = ('reference.mp4',data,'video/mp4')
                if hasattr(api.videos,'create_character'):
                    result = api.videos.create_character(name=name,video=file)
                else:
                    mode = 'generic'
                    result = api.post('/videos/characters',cast_to=dict[str,Any], body={'name':name},
                                      files={'video':file},options={'headers':{'Content-Type':'multipart/form-data'}})
            elif hasattr(api.videos,'get_character'):
                result = api.videos.get_character(identifier)
            else:
                mode = 'generic'
                result = api.get('/videos/characters/'+identifier,cast_to=dict[str,Any])
            value = result if isinstance(result,dict) else result.model_dump(mode='json',by_alias=True,exclude_unset=True)
            rows[-1].update(accessor=mode,parsed=value)
        except openai.APIStatusError as exc:
            rows[-1].update(accessor=mode,error_status=exc.status_code,error_code=exc.code)
            value = None
        assert len(rows)==before+1
        return value
    with ExitStack() as stack:
        clients = {}
        for role in ('owner','peer'):
            transport=openai.DefaultHttpxClient(verify=ssl.create_default_context(cafile=plan['ca']),trust_env=False,
                                                 event_hooks={'request':[buffer_upload], 'response':[receive(role)]})
            clients[role]=stack.enter_context(openai.OpenAI(base_url=plan['base'],api_key=plan[role],
                http_client=transport,max_retries=0,timeout=30,_strict_response_validation=True))
        own=clients['owner']
        asset=invoke(own,'create',name=plan['name'],data=clip)
        assert asset and asset['name']==plan['name']
        assert invoke(own,'get',identifier=asset['id'])==asset
        assert invoke(clients['peer'],'get',identifier=asset['id']) is None and rows[-1]['status']==404
        if plan.get('previous'):
            assert invoke(own,'get',identifier=plan['previous']['id'])==plan['previous']
        if plan.get('boundaries'):
            assert invoke(own,'create',name='影'*81,data=clip) is None and rows[-1]['status']==400
            assert invoke(own,'create',name=plan['name'],data=b'unplayable') is None and rows[-1]['status']==400
    return dict(sdk=plan['sdk'],asset=asset,rows=rows)

if __name__=='__main__':
    print(json.dumps(run(json.load(sys.stdin)),ensure_ascii=False))
