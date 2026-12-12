"""Observe the default retry behaviour of an installed OpenAI Python client."""
import hashlib
import importlib
import json
import os
import ssl

import openai


def main():
    httpx = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
    name = 'python-' + openai.__version__
    context = ssl.create_default_context(cafile=os.environ['Q4T_CLIENT_CA'])
    events = []

    def received(response):
        assert response.request.method == 'POST' and response.request.url.path == '/v1/responses'
        events.append(dict(status=response.status_code, retry=response.headers.get('x-should-retry'),
                           sha256=hashlib.sha256(response.read()).hexdigest()))

    results = {}
    with httpx.Client(verify=context, trust_env=False, timeout=12, event_hooks={'response':[received]}) as http:
        with openai.OpenAI(base_url=os.environ['Q4T_CLIENT_URL'], api_key=os.environ['Q4T_CLIENT_KEY'],
                           http_client=http) as client:
            for case in ('auth', 'busy', 'limited', 'forbidden'):
                events.clear()
                try:
                    result = client.responses.create(model='fixture', input=name + '/' + case)
                    outcome = result.output_text
                except openai.InternalServerError as exc:
                    assert exc.status_code == 502
                    outcome = exc.code
                results[case] = dict(outcome=outcome, responses=list(events))
    print(json.dumps(dict(client=name, cases=results)))


if __name__ == '__main__':
    main()
