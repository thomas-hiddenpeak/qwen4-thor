"""Offline SDK exercise using observed operations and a reconstructed result page."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
if sys.argv[1:] == ['--client']:
    import openai
    if openai.__version__.startswith('2.'):
        import httpx
    else:
        import httpx2 as httpx
    cases = json.load(sys.stdin)
    result = {}
    calls = []
    def handle(request):
        assert request.method == 'POST' and request.url.host == 'q4t.invalid'
        assert request.url.path == row['path'] and request.headers['Idempotency-Key'] == 'fixture'
        calls.append(json.loads(request.content))
        return httpx.Response(row['status'], json=row['response'])
    with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                       http_client=httpx.Client(transport=httpx.MockTransport(handle))) as client:
        for name, row in cases.items():
            data = row['body'].copy()
            try:
                page = client.conversations.items.create(row['id'], items=data.pop('items'),
                    extra_body=data, extra_headers={'Idempotency-Key':'fixture'})
                value = dict(status=200, id=page.data[0].id,
                             call_id=page.data[0].call_id, output=page.data[0].output)
                assert not page.has_more and len(page.data)==1
            except openai.APIStatusError as error:
                value = dict(status=error.status_code, code=error.code, param=error.param)
            assert calls == [row['body']]
            result[name] = dict(value, body=calls.pop())
    print(json.dumps(dict(version='python-'+openai.__version__, cases=result)))
    sys.exit()

with gzip.open(here/'observation.json.gz') as stream:
    b = json.load(stream)['after']['business']
item = b['pages']['corrected'][-1]
page = dict(object='list', data=[item], first_id=item['id'], last_id=item['id'],has_more=False)
cases = {}
for r in b['requests']:
    if r['method']=='POST' and r['path'].endswith('/items'):
        cases[r['name']] = dict(path=r['path'], id=b['conversation'], body=r['body'],
            status=r['status'], response=page if r['status']==200 else dict(error=r['error']))
paths = json.loads(Path(sys.argv[1]).read_bytes())
def execute(version):
    exe = paths['sdks'][version]
    cmd = ([paths['node'],here/'replay.mjs',exe] if version.startswith('node') else
           [exe,'-IB',here/'replay.py','--client'])
    p = subprocess.run(cmd,input=json.dumps(cases),text=True,capture_output=True,timeout=30)
    if p.returncode:
        print(version, p.stderr[-700:])
        return version, {}
    return version,json.loads(p.stdout)
with ThreadPoolExecutor(4) as pool:
    results = dict(pool.map(execute,paths['sdks']))
(here/'sdk.json.gz').write_bytes(gzip.compress(json.dumps(results).encode(),mtime=0))
assert len(cases)==5 and len(results)==6 and all(r.get('version')==k for k,r in results.items())
print('SDK versions',len(results),'conversation operations per client',len(cases))
