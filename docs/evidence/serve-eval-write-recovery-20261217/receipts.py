"""Replay real lookup requests and TLS bodies in pinned, isolated SDKs."""
import asyncio
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def cases():
    wire = json.load(gzip.open(HERE/'wire.json.gz'))
    live = json.load(gzip.open(HERE/'observation.json.gz'))['after']
    rows = []
    for r in live['business']['requests']:
        name = r['name']
        if not (r['test_key'] and r['bytes']):
            continue
        data = json.loads(wire[name+'.request'])
        if not data.pop('q4t_replay_only', False):
            continue
        rows.append(dict(name=name, body=data, key=r['test_key'], target=r['path'],
                         status=r['status'], reply=json.loads(wire[name+'.wire'])))
    return dict(capabilities=json.loads(wire['capabilities.wire']), rows=rows)


def check(bundle):
    import importlib
    import openai
    httpx = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
    sys.path.insert(0, str(bundle))
    from tools.serve_responses.eval_client import recover_eval_write, recover_eval_write_async

    inputs = cases()
    seen = []

    def reply(request):
        assert request.method == 'POST' and request.url.path == row['target']
        assert request.headers['Idempotency-Key'] == row['key']
        assert json.loads(request.content) == dict(row['body'], q4t_replay_only=True)
        seen.append(row['name'])
        return httpx.Response(row['status'], json=row['reply'])

    args = dict(api_key='offline', base_url='https://offline.invalid/v1')
    empty = dict(transport=httpx.MockTransport(reply), trust_env=False)
    verdicts = {}

    async def replay():
        nonlocal row
        with openai.OpenAI(**args, http_client=httpx.Client(**empty)) as sync:
            async with openai.AsyncOpenAI(**args, http_client=httpx.AsyncClient(**empty)) as client:
                for row in inputs['rows']:
                    params = dict(key=row['key'], capabilities=inputs['capabilities'])
                    for mode in ('sync', 'async'):
                        try:
                            target, body = row['target'], row['body']
                            result = (recover_eval_write(sync, target, body, **params)
                                      if mode == 'sync' else
                                      await recover_eval_write_async(client, target, body, **params))
                            assert row['status'] == 200 and result.to_dict() == row['reply']
                            verdict = result.id
                        except openai.APIStatusError as exc:
                            assert row['status'] == exc.status_code == 409
                            assert exc.response.json() == row['reply']
                            verdict = row['reply']['error']['code']
                        verdicts.setdefault(row['name'], []).append(verdict)

    row = None
    asyncio.run(replay())
    assert seen == [r['name'] for r in inputs['rows'] for _ in range(2)]
    return dict(version=openai.__version__, calls=len(seen), results=verdicts)


if __name__ == '__main__':
    print(json.dumps(cases() if sys.argv[1] == 'cases' else check(Path(sys.argv[1]))))
