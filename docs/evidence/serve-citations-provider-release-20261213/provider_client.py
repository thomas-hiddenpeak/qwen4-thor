"""Count the real POSTs made by the default OpenAI client during a provider rejection."""
import importlib
import json
import ssl
import sys

import openai

plan = json.load(sys.stdin)
httpx = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
observed = []


def record(response):
    assert response.request.method == 'POST' and response.request.url.path == '/v1/responses'
    observed.append(dict(status=response.status_code, retry=response.headers.get('x-should-retry'),
                         body=response.read().decode()))


with httpx.Client(verify=ssl.create_default_context(cafile=plan['ca']),trust_env=False,
                  timeout=155,event_hooks={'response':[record]}) as http:
    with openai.OpenAI(base_url=plan['base'],api_key=plan['key'],http_client=http) as client:
        try:
            client.responses.create(**plan['payload'])
        except openai.InternalServerError as error:
            accepted=error.status_code==502 and error.code=='shell_resource_failed'
        except openai.APIStatusError:
            accepted=False
        else:
            accepted=False
print(json.dumps(dict(sdk=openai.__version__,attempts=observed,expected_error=accepted)))
