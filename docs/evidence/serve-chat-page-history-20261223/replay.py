"""Check the original Chat page selectors through an in-memory OpenAI transport."""
import asyncio
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, sys.argv[1])
sys.path.append(sys.argv[2])
from tools.serve_audit.creation_recovery_matrix import bound_record
from tools.serve_chat_storage import python_client as api

stage = 'serve-chat-history-guard-20261217'
requests, wire = (bound_record(Path(sys.argv[3]), stage, field+'.json.gz') for field in ('requests', 'wire'))
rows = {r['name']: r for r in requests}
old, new = [rows['first-'+name]['history'][0] for name in 'ab']
first = json.loads(wire['first-b.wire'])
original = json.loads(wire['first-a.wire'])
assert old != new and first['first_id'] == original['first_id'] and first != original
cursor = first['first_id']
validate = api.stored_messages_validator()
tag = 'q4t_history_id'
identity = 'chatcmpl-guard-thor'


async def one(sync, case):
    sent = []
    initial = old if case in ('stale', 'copy-tag', 'wire-tag', 'drop-tag') else new
    query = {tag: initial, 'limit': 1, 'order':'asc'}
    if case == 'valid-last':
        query['after'] = cursor
    if case == 'bad-tag':
        query[tag] = new.upper()

    def handle(req):
        assert req.url.host == 'q4t.invalid' and req.method == 'GET'
        assert req.url.path == '/v1/chat/completions/' + identity + '/messages'
        assert not sent and req.headers.get('x-stainless-retry-count') == '0'
        params = parse_qs(req.url.query.decode())
        assert params['limit'] == ['1'] and params['order'] == ['asc']
        assert set(params) <= {'limit', 'order', 'after', tag}
        sent.append(params)
        current = params.get(tag, [None])[0]
        name = 'first-b'
        if case == 'wire-tag':
            query[tag] = new
        elif case == 'drop-tag':
            del query[tag]
        elif case == 'valid-first':
            query[tag] = old
        elif case == 'valid-last':
            name = 'last-b'
            del query['after']
        elif case == 'wire-after':
            name = 'last-b'
            query['after'] = cursor
        elif current != new:
            name = 'stale-messages'
        row = rows[name]
        headers = {'content-type': 'application/json'}
        if row['history']:
            headers['X-Q4T-Chat-History'] = row['history'][0]
        else:
            headers['X-Should-Retry'] = 'false'
        return httpx.Response(row['status'], content=wire[name+'.wire'].encode(), headers=headers)

    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='offline', base_url='https://q4t.invalid/v1',
        http_client=(httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(handle)))
    copy = client.with_options
    def make_reader(**kwargs):
        if case == 'copy-tag':
            query[tag] = new
        return copy(**kwargs)
    client.with_options = make_reader
    opts = dict(extra_query=query, validator=validate, expected_count=2)
    try:
        page = (api.list_stored_messages(client, identity, **opts) if sync else
                await api.list_stored_messages_async(client, identity, **opts))
        if page == first:
            outcome = 'first-b'
        else:
            assert page == json.loads(wire['last-b.wire'])
            outcome = 'last-b'
    except openai.APIStatusError as err:
        assert err.status_code == 409 and err.code == 'stored_chat_history_changed'
        outcome = 'stale'
    except ValueError as err:
        outcome = str(err)[:90]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    route = 'none'
    if sent:
        route = {old:'a', new:'b', new.upper():'bad'}[sent[0][tag][0]]
        if sent[0].get('after'):
            assert sent[0]['after'] == [cursor]
            route += '-after'
    return [outcome, route]

async def main():
    cases = ('control','stale','copy-tag','wire-tag','drop-tag','wire-after','valid-first','valid-last','bad-tag')
    data = {}
    for sync in (True, False):
        data['sync' if sync else 'async'] = {case: await one(sync,case) for case in cases}
    print(json.dumps({'version':openai.__version__, **data}))

asyncio.run(main())
