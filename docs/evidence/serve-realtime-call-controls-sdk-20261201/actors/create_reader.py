"""Submit one offer through an installed Python SDK and return its raw SDP answer."""
import hashlib
import json
import ssl
import sys
from urllib.parse import urlsplit

import openai

args = json.load(sys.stdin)
endpoint = urlsplit(args["base"])
assert (endpoint.scheme, endpoint.hostname, endpoint.path) == ("https", "127.0.0.1", "/v1")
assert endpoint.port and not (endpoint.username or endpoint.query or endpoint.fragment)
assert args["sdk"] == "python-" + openai.__version__
result = []

def observe(response):
    request = response.request
    assert (request.method, str(request.url)) == ("POST", args["base"] + "/realtime/calls")
    assert request.headers["authorization"] == "Bearer " + args["key"]
    result.append(dict(method=request.method, path=request.url.path,
                       lang=request.headers["x-stainless-lang"],
                       version=request.headers["x-stainless-package-version"],
                       content_type=request.headers["content-type"],
                       request_sha256=hashlib.sha256(request.read()).hexdigest()))

tls = ssl.create_default_context(cafile=args["ca"])
http = openai.DefaultHttpxClient(verify=tls, trust_env=False, event_hooks={"response": [observe]})
with openai.OpenAI(api_key=args["key"], base_url=args["base"], http_client=http,
                   max_retries=0, timeout=12) as client:
    answer = client.realtime.calls.create(**args["offer"])
    response = answer.response
    assert response.status_code == 201 and len(result) == 1
    assert answer.content == response.content and response.headers["content-type"] == "application/sdp"
    print(json.dumps(dict(**result[0], sdk=args["sdk"], mode="resource", status=response.status_code,
                          trace=response.headers["x-request-id"], location=response.headers["location"],
                          answer=answer.text, reply_sha256=hashlib.sha256(answer.content).hexdigest())))
