"""Exercise the selected SDK against in-memory streams and input pages."""
import asyncio
from copy import deepcopy
import json
import secrets
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, sys.argv[1])
from tools.serve_responses import stream_client as api, tool_input_recovery as helper

from tools.examples.response_project_title import verified_project_title, ProjectTitleMismatch

fixtures = json.load(sys.stdin)


def bindings_for(row, multi):
    source = row['source']
    proposals = [d['proposal'] for d in source['review']] if 'review' in source else None
    history = dict(inherited=row['before'], referenced_items=row.get('promptItems',[]) + row.get('storedRefs',[]))
    bindings = helper.tool_followup_bindings(
        source['resource'], source['results'], row['body'], request=source['request'],
        response_id=source['resource']['id'], multi_agent=multi, before=row['before'], submission_targets=row['proof'],
        tool_history=source['history'], mcp_decisions=source.get('review'), limit=row['limit'], max_pages=row['budget'],
        **(dict(parent_mcp_approval_requests=row['parentReview']) if 'parentReview' in row else {}), parent_prompt_version=row.get('pv'), followup_prompt_version=row.get('fv'), followup_prompt_items=row.get('promptItems'))
    if row.get('private'):
        history['inherited'] = row['private']
        history['sealed_prefix'] = source['history']['sealed_prefix']
    assert bindings == dict(tool_history=history, mcp_approval_requests=proposals, prompt_version=row['fv'])
    return bindings


def save(row, key, scope, multi):
    cursor = api.ResponseStreamCursor()
    bindings = bindings_for(row, multi)
    try:
        api.read_response_terminal(row['prefix'], request=row['body'], cursor=cursor, **bindings)
    except api.ResponseStreamProtocolError as e:
        assert 'before a terminal' in str(e), str(e)
    assert cursor.sequence_number == row['after'] and cursor.response_id == row['rid'] and not cursor.terminal
    return cursor, cursor.checkpoint(key=key, scope=scope)


async def run(sync):
    logs = {}
    for name, original in fixtures.items():
        for beta, multi in ((False, False), (True, False), (False, True), (True, True)):
            row, sent = deepcopy(original), []
            src = row['source']
            key, scope = secrets.token_bytes(32), 'fixture/' + str(beta)
            mode = row['mode']
            if mode == 'resume':
                cursor, token = save(dict(row, pv=row.get('issued', row['pv'])), key, scope, True)

            def handle(req):
                assert req.url.host == 'q4t.invalid' and len(sent) < 10
                assert req.headers.get('openai-beta') == ('responses_multi_agent=v1' if multi else None)
                if mode == 'key' and not sent:
                    assert req.method == 'POST' and req.headers['idempotency-key'] == row['key']
                    assert json.loads(req.content) == dict(row['body'], q4t_replay_only=True)
                else:
                    assert req.method == 'GET' and not req.content and 'idempotency-key' not in req.headers
                assert req.headers['authorization'] == 'Bearer fixture'
                sent.append([req.method, req.url.raw_path.decode(), req.headers.get('openai-beta')])
                index = (len(sent) - 1) % row['calls']
                if row.get('alter')=='late-loss' and len(sent)==row['calls']:
                    raise httpx.ReadError('Lost last input page')
                payload = row['reply'] if index == 0 else row['pages'][index-1]
                if isinstance(payload, str):
                    return httpx.Response(200, content=payload.encode(), headers={'content-type':'text/event-stream'})
                return httpx.Response(200, json=payload, headers={'x-should-retry':'true'})

            transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(handle))
            client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
                api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=2, http_client=transport)
            args = client, src['resource'], src['results'], row['body']
            opts = dict(request=src['request'], response_id=src['resource']['id'], before=row['before'],
                        submission_targets=row['proof'], tool_history=src['history'], mcp_decisions=src.get('review'),
                        beta=beta, multi_agent=multi, limit=row['limit'], max_pages=row['budget'],
                        **(dict(parent_mcp_approval_requests=row['parentReview']) if 'parentReview' in row else {}), parent_prompt_version=row.get('pv'), followup_prompt_version=row.get('fv'), followup_prompt_items=row.get('promptItems'))
            if mode == 'key':
                opts.update(key=row['key'], capabilities=row['capabilities'])
                call = helper.recover_tool_followup if sync else helper.recover_tool_followup_async
            else:
                opts.update(followup_id=row['rid'])
                call = helper.read_tool_followup if sync else helper.read_tool_followup_async
            if mode == 'resume':
                opts.update(checkpoint=token, checkpoint_key=key, checkpoint_scope=scope)
                call = helper.resume_tool_followup if sync else helper.resume_tool_followup_async
            received = False
            try:
                bindings = bindings_for(row, multi)
                reply = call(*args, **opts) if sync else await call(*args, **opts)
                received = True
                assert reply.id == row['rid'] and reply.status == 'completed'
                projection = {} if mode == 'key' else dict(retrieval_include=[])
                review = deepcopy(src['review'][0])
                alter = row.get('alter')
                if alter=='missing-bindings':
                    bindings = None
                if alter=='foreign-approval':
                    bindings['mcp_approval_requests'][0]['id'] = 'other'
                if alter=='false-review':
                    review['approve'] = False
                if alter=='changed-version':
                    bindings['prompt_version']['version'] = '4'
                value = verified_project_title(reply, submitted=row['body'], review=review,
                                               record=row['record'], bindings=bindings, **projection)
            except ProjectTitleMismatch:
                value = 'unsupported-answer'
            except openai.APIConnectionError:
                value = 'lost'
            except (api.ResponseStreamProtocolError, api.ResponseStreamError):
                value = 'invalid'
            finally:
                if sync:
                    client.close()
                else:
                    await client.close()
            assert row == original
            if mode == 'resume':
                assert cursor.checkpoint(key=key, scope=scope) == token
            logs[f'{int(beta)}{int(multi)}/' + name] = [value, received, sent]
    return logs


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), async_=asyncio.run(run(False)))))
