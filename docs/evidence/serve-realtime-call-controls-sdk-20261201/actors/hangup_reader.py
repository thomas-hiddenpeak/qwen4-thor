"""Send one scoped call hangup through the installed Realtime SDK accessor."""
import hashlib
import json
import re
import ssl
import sys
from urllib.parse import urlsplit
import openai

args = json.load(sys.stdin)
uri = urlsplit(args['base'])
assert uri.scheme == 'https' and uri.hostname == '127.0.0.1' and uri.port
assert uri.path == '/v1' and not (uri.query or uri.username or uri.fragment)
assert args['sdk'] == 'python-' + openai.__version__
assert args['role'] in ('alpha', 'beta') and args['expected'] in (200, 404)
assert re.fullmatch(r'rtc_[a-zA-Z0-9_-]+', args['id'])
route = '/realtime/calls/' + args['id'] + '/hangup'
rows = []

def capture(response):
    request = response.request
    assert request.method == 'POST' and str(request.url) == args['base'] + route
    assert request.headers['authorization'] == 'Bearer ' + args['key']
    request_bytes = request.read()
    raw = response.read()
    assert request_bytes == b'' and len(raw) < 2048 and args['key'].encode() not in raw
    error = json.loads(raw)['error']['code'] if raw else None
    rows.append(dict(sdk=args['sdk'], mode='resource', action='hangup', role=args['role'],
                     method=request.method, path=request.url.path, query=request.url.query.decode(),
                     lang=request.headers['x-stainless-lang'], version=request.headers['x-stainless-package-version'],
                     status=response.status_code, trace=response.headers['x-request-id'],
                     bytes=len(raw), error=error, request_sha256=hashlib.sha256(request_bytes).hexdigest(),
                     reply_sha256=hashlib.sha256(raw).hexdigest()))

ctx = ssl.create_default_context(cafile=args['ca'])
http = openai.DefaultHttpxClient(verify=ctx, trust_env=False, event_hooks={'response':[capture]})
with openai.OpenAI(api_key=args['key'], base_url=args['base'], http_client=http, max_retries=0, timeout=12) as client:
    try:
        result = client.realtime.calls.hangup(args['id'])
        assert result is None and args['expected'] == 200
    except openai.APIStatusError as exc:
        assert exc.status_code == args['expected'] == 404 and exc.code == 'not_found'

assert len(rows) == 1
row = rows[0]
assert row['status'] == args['expected'] and row['version'] == openai.__version__
assert (row['bytes'] == 0 and row['error'] is None) if row['status'] == 200 else (row['error'] == 'not_found')
print(json.dumps(row))
