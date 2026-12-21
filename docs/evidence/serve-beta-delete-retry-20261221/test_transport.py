"""Exercise the inner client stream type offline, including the initial reproduction."""
from pathlib import Path
import json
import subprocess
import sys


here = Path(__file__).resolve().parent
paths = json.loads((here/'paths.json').read_bytes())
error = dict(error=dict(code='stored_write_outcome_unknown', message='offline'))
mock = ('httpx.MockTransport(lambda req: httpx.Response(409, '
        'headers={"x-should-retry":"false"},json=' + repr(error) + ') '
        'if req.headers["x-stainless-retry-count"] == "1" else '
        'httpx.Response(200, json=dict(id="resp_fixture", object="response.deleted", deleted=True)))')


def run(source, sdk, mode, loss, old=False):
    assert 'transport=httpx.MockTransport' in source
    payload = dict(sdk=sdk, mode=mode, loss=loss, key='fixture', beta=None,
                   ca='/etc/ssl/certs/ca-certificates.crt', origin='https://q4t.invalid', id='resp_fixture')
    test = subprocess.run([paths[sdk], '-IB', '-c', source], input=json.dumps(payload).encode(),
                          capture_output=True, timeout=10)
    if old:
        assert test.returncode and b'assert isinstance(response.stream, AsyncByteStream)' in test.stderr
        print('reproduced synchronous stream mismatch on Python 2.33.0 async')
    else:
        if test.returncode:
            print(test.stderr.decode()[-1800:], file=sys.stderr)
        assert not test.returncode
        r = json.loads(test.stdout)
        assert len(r['calls']) == 2 and r['code'] == error['error']['code']
        print(sdk, mode, loss, r['status'], r['code'])


original = (here/'first/retry.py').read_text()
run(original.replace('with httpx.Client(verify=context,', 'with httpx.Client(transport=' + mock + ',')
    .replace('max_retries=2', 'max_retries=1'), 'python-2.33.0', 'async', 'before', True)
current = (here/'retry.py').read_text().replace('options = dict(verify=context,',
                                                'options = dict(transport=' + mock + ',')
for version in sorted(paths):
    if version.startswith('python-'):
        for kind in ('sync', 'async'):
            run(current, version, kind, 'before')
run(current, 'python-3.55.1', 'sync', 'after')
