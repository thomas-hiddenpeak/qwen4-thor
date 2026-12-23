"""Issue four scoped Realtime grants through one installed SDK on the local TLS fixture."""
import hashlib
import json
import ssl
import sys
import time
from typing import Any
from urllib.parse import urlsplit

import openai


def issue(app, method, request):
    if method == 'translation':
        translations = getattr(app.realtime, 'translations', None)
        if translations is None:
            return app.post('/realtime/translations/client_secrets', cast_to=dict[str, Any], body=request), 'generic'
        resource = translations.client_secrets
    else:
        resource = {'standard':app.realtime.client_secrets,
                    'legacy':app.beta.realtime.sessions,
                    'transcription':app.beta.realtime.transcription_sessions}[method]
    return resource.create(**request), 'resource'


def main():
    cfg = json.loads(sys.stdin.readline())
    base = urlsplit(cfg['base'])
    assert (base.scheme,base.hostname,base.path) == ('https','127.0.0.1','/v1')
    assert base.port and not any((base.username,base.password,base.query,base.fragment))
    assert cfg['version'] == openai.__version__
    observed = []
    def receive(response):
        req = response.request
        assert (req.url.host,req.url.port) == (base.hostname,base.port)
        assert req.headers['authorization'] == 'Bearer '+cfg['key'] and not observed
        payload = response.read()
        assert len(payload) <= 262144
        observed.append(dict(method=req.method,path=req.url.path,query=req.url.query.decode(),
            body=json.loads(req.content),beta=req.headers.get('openai-beta'),
            sdk_language=req.headers.get('x-stainless-lang'),sdk_version=req.headers.get('x-stainless-package-version'),
            status=response.status_code,trace=response.headers.get('x-request-id'),
            cache=response.headers.get('cache-control'),mime=response.headers['content-type'].split(';')[0],
            reply=json.loads(payload),wire_sha256=hashlib.sha256(payload).hexdigest()))
    http = openai.DefaultHttpxClient(verify=ssl.create_default_context(cafile=cfg['ca']),
                                     trust_env=False,event_hooks={'response':[receive]})
    with openai.OpenAI(base_url=cfg['base'],api_key=cfg['key'],http_client=http,max_retries=0,timeout=25) as client:
        print(json.dumps({'version':openai.__version__}),flush=True)
        for line in sys.stdin:
            request = json.loads(line)
            start = int(time.time())
            parsed, accessor = issue(client,request['kind'],request['params'])
            if not isinstance(parsed,dict):
                parsed = parsed.model_dump(mode='json',exclude_unset=True,by_alias=True)
            assert len(observed) == 1
            # This pipe is consumed in memory by the parent that immediately redeems the bearer.
            # Only its digest and redacted public shape are retained by the recorder.
            print(json.dumps(dict(wire=observed.pop(),parsed=parsed,accessor=accessor,
                                  since=start,until=int(time.time()))),flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(f'Credential reader failed ({type(error).__name__})',file=sys.stderr)
        raise SystemExit(1)
