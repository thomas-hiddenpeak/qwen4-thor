"""Exercise the remaining SDK/format pairs on the recorded TLS response bodies."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from bridge import exchange

data = json.loads((here.parents[1] / '.q4t-work' / here.name /
                   'after/http/business.json').read_bytes())
sdks = json.loads((here / 'paths.json').read_bytes())['sdks']
requests = {r['name']: r for r in data['requests']}

def check(pair):
    sdk, mode = pair
    body = json.loads(requests[mode + '-0']['body'])
    attempts = []
    def send(index, raw, path, key):
        name = mode + '-' + index
        request = requests[name]
        assert request['path'] == path and request['retry'] == index
        assert json.loads(raw) == json.loads(request['body'])
        assert key == 'receipt-' + sdk.split('-')[0]
        attempts.append(index)
        return dict(status=request['status'], headers=request['headers'],
                    body=data['wire'][name])
    answer = exchange(sdk, body, send)
    assert answer['id'] == data['ids'][mode] and attempts == ['0', '1']
    return dict(mode=mode, **answer)

jobs = [(sdk, mode) for sdk in sdks for mode in ('json', 'sse')
        if data['sdk'][mode]['sdk'] != sdk]
with ThreadPoolExecutor(3) as pool:
    rows = list(pool.map(check, jobs))
assert len(rows) == 10
(here / 'extra.json').write_text(json.dumps(rows, indent=2) + '\n')
print('PASS', len(rows), 'recorded exchanges')
