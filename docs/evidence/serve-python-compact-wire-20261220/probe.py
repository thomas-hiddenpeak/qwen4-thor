"""Replay the documented SDK calls on a private in-memory transport."""
import asyncio
from contextlib import nullcontext
import importlib
import json
from pathlib import Path
import runpy
import sys
from unittest.mock import patch

import openai
import pydantic

http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import compact_client as api
from write_client import single_write_client

tag = 'python-'+openai.__version__
previous = sys.argv[2] == 'old'
fixtures = runpy.run_path(str(Path(__file__).with_name('cases.py')))
rows = list(fixtures['cases'](tag, previous))
digest = fixtures['digest']


async def exercise(sync, workload):
    sent, results = [], {}

    def dispatch(request):
        assert request.url.host == 'q4t.invalid' and request.method == 'POST'
        assert request.headers['authorization'] == 'Bearer fixture'
        assert request.headers.get('x-stainless-retry-count') == '0'
        body = json.loads(request.content)
        path = request.url.raw_path.decode()
        sent.append([path, digest(body)])
        if len(sent) == 1:
            assert path == '/v1/responses/compact'+('?beta=true' if beta else '')
            assert digest(body) == digest(row['request'])
            return http.Response(status, content=content, headers=headers)
        assert len(sent) == 2 and path == '/v1/responses'
        assert digest(body) == digest(fixtures['resume'](row))
        return http.Response(200, json=row.get('reply', {'id': 'offline'}))

    auth = dict(api_key='fixture')
    token = nullcontext()
    if workload:
        from openai.auth._workload import WorkloadIdentityAuth
        auth = dict(api_key=None, workload_identity={
            'client_id': 'fixture', 'identity_provider_id': 'fixture', 'service_account_id': 'fixture',
            'provider': {'token_type': 'jwt', 'get_token': lambda: 'fixture'}})
        token = patch.object(WorkloadIdentityAuth, '_fetch_token_from_exchange',
                             return_value={'access_token': 'fixture', 'expires_in': 3600})
    transport = (http.Client if sync else http.AsyncClient)(
        transport=http.MockTransport(dispatch), trust_env=False, follow_redirects=True)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        **auth, base_url='https://q4t.invalid/v1', http_client=transport, max_retries=2)
    try:
        with token:
            for row, content, status, headers in rows:
                key = row['key']
                if workload and status != 401:
                    continue
                sent.clear()
                beta = row['query'] == 'beta=true'
                assert key.startswith('beta/') == beta
                outcome = 'rejected'
                try:
                    if previous:
                        request = single_write_client(sdk).post(
                            '/responses/compact'+('?beta=true' if beta else ''),
                            body=row['request'], cast_to=object)
                        raw = request if sync else await request
                        window = api.CompactWindow.model_validate(raw, strict=True)
                    elif sync:
                        window = api.compact_window(sdk, row['request'], beta=beta)
                    else:
                        window = await api.compact_window_async(sdk, row['request'], beta=beta)
                except openai.APIStatusError as error:
                    assert error.status_code == status >= 300
                    outcome = str(status)
                except ValueError:
                    assert status < 300 and not row['valid'] and not previous, key
                else:
                    assert previous or row['valid'], key
                    outcome = 'accepted'
                    if not previous:
                        wire = window.to_dict()
                        assert digest(wire) == digest(row['window']), key
                        expected = fixtures['resume'](row)
                        body = dict(expected, input=wire['output']+expected['input'][len(wire['output']):])
                        request = single_write_client(sdk).responses.create(**body)
                        answer = request if sync else await request
                        assert answer.id == row.get('reply', {'id':'offline'})['id']
                        outcome = 'sent'
                assert len(sent) == 1+(outcome == 'sent'), key
                assert sdk.max_retries == 2 and transport.follow_redirects
                results[key] = [outcome, sent.copy()]
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


async def run():
    result = {'sdk': tag, 'pydantic': pydantic.__version__}
    for mode in ('sync', 'async'):
        result[mode] = await exercise(mode == 'sync', False)
        if not previous and tag != 'python-2.8.1':
            result[mode+'-workload'] = await exercise(mode == 'sync', True)
    print(json.dumps(result))


asyncio.run(run())
