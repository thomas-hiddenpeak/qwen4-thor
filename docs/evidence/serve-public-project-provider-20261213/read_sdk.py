"""Read the observed provider success and errors through an installed Python SDK."""
import gzip
import importlib
import json
from pathlib import Path
import sys

import openai

httpx = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
here = Path(__file__).resolve().parent
wire = json.loads(gzip.decompress((here/'http.json.gz').read_bytes()))
run = json.loads((here/'result.json').read_bytes())['business']
statuses = {r['name']:r['http'] for r in run['requests']}
names = ['stored', 'denied', 'foreign-response', 'upstream-error']
calls = []


def transport(request):
    name = names[len(calls)]
    create = name in ('denied', 'upstream-error')
    assert request.method == ('POST' if create else 'GET')
    path = '/v1/responses' + ('' if create else '/' + run['response_id'])
    assert request.url.path == path
    calls.append(name)
    return httpx.Response(statuses[name], content=wire[name].encode(), headers={'content-type':'application/json'})


def main():
    results = []
    with httpx.Client(transport=httpx.MockTransport(transport), trust_env=False) as http:
        with openai.OpenAI(api_key='offline', base_url='https://fixture.invalid/v1',
                           max_retries=0, http_client=http) as client:
            response = client.responses.retrieve(run['response_id'])
            assert response.id == run['response_id'] and response.output_text == run['tree']
            for name, kind in [('denied', openai.PermissionDeniedError), ('foreign-response', openai.NotFoundError),
                               ('upstream-error', openai.InternalServerError)]:
                try:
                    if name == 'foreign-response':
                        client.responses.retrieve(run['response_id'])
                    else:
                        client.responses.create(model='recorded', input='Read the project record.')
                except openai.APIStatusError as exc:
                    original = json.loads(wire[name])['error']
                    assert isinstance(exc, kind) and exc.status_code == statuses[name] and exc.code == original['code']
                    results.append(dict(case=name, status=exc.status_code, code=exc.code, exception=type(exc).__name__))
                else:
                    raise AssertionError('Missing status error for ' + name)
    assert calls == names
    print(json.dumps(dict(version=openai.__version__, tree=response.output_text, calls=calls, errors=results)))


if __name__ == '__main__':
    main()
