"""A lost receipt, a zero-sequence disconnect and both outcomes of cancellation."""
from contextlib import closing
from http.client import HTTPSConnection
import json
from urllib.parse import parse_qs

import httpx2
import openai


async def exercise(reader, single_write_client, record, ctx, keys, model, front, observe, bind):
    calls = record['requests']


    def sdk(tenant):
        async def sent(req):
            assert len(calls) < 18
            query = parse_qs(req.url.query.decode())
            assert query.get('beta') == ['true']
            body = json.loads(req.content) if req.content else None
            calls.append(dict(tenant=tenant, method=req.method, path=req.url.raw_path.decode(),
                              retry=req.headers.get('x-stainless-retry-count'),
                              key=req.headers.get('idempotency-key'), body=body,
                              gateway=record['gateways'][-1]))
            assert calls[-1]['retry'] == '0'

        async def received(reply):
            calls[-1].update(status=reply.status_code, retry_hint=reply.headers.get('x-should-retry'))

        transport = httpx2.AsyncClient(verify=ctx, trust_env=False, follow_redirects=False,
                                  event_hooks=dict(request=[sent], response=[received]))
        return openai.AsyncOpenAI(api_key=keys[tenant], http_client=transport,
                             base_url=f'https://127.0.0.1:{front}/v1', max_retries=0, timeout=35)

    def store(label, obj):
        record[label] = obj.model_dump(mode='json', by_alias=True, exclude_unset=True)

    async def prefix(client, payload, key, name, first_text=False):
        frames = record[name] = []
        stream = await single_write_client(client).beta.responses.create(
            **payload, extra_headers={'Idempotency-Key': key})
        async with stream:
            async for event in stream:
                assert event.sequence_number == len(frames) < 64
                frames.append(event.model_dump(mode='json', by_alias=True, exclude_unset=True))
                if not first_text or (event.type == 'response.output_text.delta' and event.delta):
                    return frames[0]['response']['id']
        raise AssertionError('Never saw expected prefix')

    with closing(HTTPSConnection('127.0.0.1', front, context=ctx, timeout=8)) as c:
        c.request('GET', '/v1/capabilities', headers={'Authorization': 'Bearer ' + keys['alpha']})
        r = c.getresponse()
        assert r.status == 200
        caps = json.loads(r.read())
    record['receipt'] = caps['responses']['creation_receipt']
    aliases = dict(beta=True)
    base = dict(model=model, input='What is 17 plus 25? Reply with just the number.',
                temperature=0, reasoning={'effort': 'none'}, max_output_tokens=32,
                store=True, background=True, stream=False)
    observe('baseline')
    async with sdk('alpha') as client:
        async with single_write_client(client).beta.responses.with_streaming_response.create(
                **base, extra_headers={'Idempotency-Key': 'async-unread'}) as reply:
            assert reply.status_code == 200
        assert reply.is_closed and not reply.http_response.is_stream_consumed
        record['unread'] = True
        observe('created')
        recovered = await reader.recover_stored_response_async(client, base, key='async-unread',
                                                    capabilities=caps, **aliases)
        store('recovered', recovered)
        rid = recovered.id
        store('retrieved', await reader.retrieve_stored_response_async(client, base, response_id=rid, **aliases))
        store('late_cancel', await reader.cancel_background_response_async(client, base, response_id=rid, **aliases))
        async with sdk('beta') as other:
            try:
                await reader.retrieve_stored_response_async(other, base, response_id=rid, **aliases)
            except openai.NotFoundError:
                pass
            else:
                raise AssertionError('Leaked cross-tenant response')
            try:
                await reader.recover_stored_response_async(other, base, key='async-unread', capabilities=caps, **aliases)
            except openai.ConflictError as error:
                assert error.code == 'stored_write_outcome_unknown'
                record['foreign_key'] = error.code
            else:
                raise AssertionError('Leaked cross-tenant receipt')
        observe('read_back')
        streamed = dict(base, stream=True, stream_options={'include_obfuscation': False})
        second = await prefix(client, streamed, 'async-zero', 'zero')
    observe('disconnected')
    bind()
    async with sdk('alpha') as client:
        cursor = reader.ResponseStreamCursor(second, 0)
        resumed = await reader.resume_stored_response_async(client, streamed, cursor=cursor, **aliases)
        store('resumed', resumed)
        record.update(sequence=cursor.sequence_number, terminal=cursor.terminal)
        store('full', await reader.retrieve_stored_response_async(client, streamed, response_id=second, **aliases))
        observe('reconnected')
        long = dict(streamed, max_output_tokens=512,
                    input='Count from 1 to 500. Write every number on its own line. Begin immediately.')
        third = await prefix(client, long, 'async-cancel', 'partial', True)
        observe('active', idle=False)
        store('cancel', await reader.cancel_background_response_async(client, long, response_id=third, **aliases))
        observe('cancelled')
        store('confirmed', await reader.retrieve_stored_response_async(client, long, response_id=third, **aliases))
        observe('confirmed')


def check_both(record, reader, single_write_client, keys, model, front, get, bind, tls, sdk):
    import asyncio
    import os
    import ssl
    import subprocess
    import time
    from pathlib import Path

    def observe(record, label, idle=True):
        for _ in range(90):
            status, buf = get('/metrics')
            assert status == 200
            values = dict(line.rsplit(' ', 1) for line in buf.decode().splitlines()
                          if line.startswith('q4t_'))
            status, raw = get('/v1/config')
            assert status == 200
            jobs = json.loads(raw)['responses_background']
            row = dict(label=label, owned=jobs['owned'], running=jobs['running'],
                       prompt=int(values['q4t_prompt_tokens_total']),
                       generated=int(values['q4t_generation_tokens_total']))
            for tenant in keys:
                def counter(metric):
                    return int(values[f'q4t_client_rate_{metric}{{client="{tenant}"}}'])
                row[tenant] = dict(admitted=counter('admitted_total'),
                                   tokens=counter('settled_tokens_total'),
                                   reserved=counter('reserved_tokens'))
            if not idle or not (row['owned'] or row['alpha']['reserved']):
                record['observations'].append(row)
                return
            time.sleep(.1)
        raise AssertionError(row)

    def started():
        return dict(gateways=[record['gateways'][-1]], requests=[], observations=[])

    def switch(child):
        bind()
        child['gateways'].append(record['gateways'][-1])

    python = record['async'] = started()
    python.update(sdk=openai.__version__, transport=httpx2.__version__)
    ctx = ssl.create_default_context(cafile=tls['certificate'])
    asyncio.run(exercise(reader, single_write_client, python, ctx, keys, model, front,
                         lambda *a, **kw: observe(python, *a, **kw), lambda: switch(python)))
    print('Async client complete', len(python['requests']), flush=True)
    node = record['node'] = started()
    script = Path(__file__).with_name('node.mjs')
    env = dict(PATH=os.environ['PATH'], NODE_EXTRA_CA_CERTS=tls['certificate'])
    # Send temporary keys only through the child pipe.
    with subprocess.Popen(['node', script, sdk], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, env=env) as proc:
        def send(**msg):
            print(json.dumps(dict(msg, gateway=record['gateways'][-1])), file=proc.stdin, flush=True)

        try:
            send(keys=keys, model=model, front=front)
            for i in range(9):
                value = proc.stdout.readline(1 << 20)
                assert value.endswith('\n')
                data = json.loads(value)
                if 'result' in data:
                    assert i == 8 and all(key not in value for key in keys.values())
                    assert not {'gateways', 'observations'}.intersection(data['result'])
                    node.update(data['result'])
                    break
                label = data['label']
                observe(node, label, idle=label != 'active')
                if label == 'disconnected':
                    switch(node)
                send(label=label)
            assert len(node['requests']) == 12 and proc.wait(timeout=8) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
    print('Node client complete', len(node['requests']), flush=True)
