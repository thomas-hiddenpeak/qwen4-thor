"""Read only the loopback fixture with the installed Python SDK."""
import json
import sys

import openai

url = sys.argv[1]
assert url.startswith('http://127.0.0.1:')
cases = json.load(sys.stdin)
rows = {}


def read(client, name, mode):
    case = cases[name]
    after = case['count'] - 2 if mode == 'suffix' else None
    row = name + '/' + mode
    try:
        if mode == 'json':
            result = client.responses.retrieve(case['id'])
            size = None
        else:
            options = {} if after is None else {'starting_after': after}
            with client.responses.retrieve(case['id'], stream=True, **options) as stream:
                events = list(stream)
            start = 0 if after is None else after + 1
            assert [x.sequence_number for x in events] == list(range(start, case['count']))
            result = events[-1].response
            size = len(events)
        assert result.id == case['id'] and result.status == case['status']
        assert [x.type for x in result.output] == case['kinds']
        rows[row] = [200, result.status, size]
    except openai.APIStatusError as exc:
        rows[row] = [exc.status_code, exc.code, None]


def api(key):
    return openai.OpenAI(base_url=url, api_key=key, max_retries=0, timeout=5)


with api('cpu-a') as client:
    for name, case in cases.items():
        if case['original']:
            read(client, name, 'full')
            if name in ('audio-replay', 'summary'):
                read(client, name, 'suffix')
        else:
            read(client, name, 'json')
            read(client, name, 'suffix' if name in ('text-delta', 'pcm-missing', 'web-source') else 'full')
with api('cpu-b') as client:
    read(client, 'audio-replay', 'tenant')
print(json.dumps({'version': 'python-' + openai.__version__, 'rows': rows}))
