"""A lost receipt, a zero-sequence disconnect and both outcomes of cancellation."""
from contextlib import closing
from http.client import HTTPSConnection
import json
import time
from urllib.parse import parse_qs

import httpx2
import openai


def exercise(reader, single_write_client, record, ctx, keys, model, front, get, bind):
    calls = record['requests']

    def observe(label, idle=True):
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

    def sdk(tenant):
        def sent(req):
            assert len(calls) < 18
            query = parse_qs(req.url.query.decode())
            assert query.get('beta') == ['true']
            body = json.loads(req.content) if req.content else None
            calls.append(dict(tenant=tenant, method=req.method, path=req.url.raw_path.decode(),
                              retry=req.headers.get('x-stainless-retry-count'),
                              key=req.headers.get('idempotency-key'), body=body,
                              gateway=record['gateways'][-1]))
            assert calls[-1]['retry'] == '0'

        def received(reply):
            calls[-1].update(status=reply.status_code, retry_hint=reply.headers.get('x-should-retry'))

        transport = httpx2.Client(verify=ctx, trust_env=False, follow_redirects=False,
                                  event_hooks=dict(request=[sent], response=[received]))
        return openai.OpenAI(api_key=keys[tenant], http_client=transport,
                             base_url=f'https://127.0.0.1:{front}/v1', max_retries=0, timeout=35)

    def store(label, obj):
        record[label] = obj.model_dump(mode='json', by_alias=True, exclude_unset=True)

    def prefix(client, payload, key, name, first_text=False):
        frames = record[name] = []
        stream = single_write_client(client).beta.responses.create(
            **payload, extra_headers={'Idempotency-Key': key})
        with stream:
            for event in stream:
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
    with sdk('alpha') as client:
        with single_write_client(client).beta.responses.with_streaming_response.create(
                **base, extra_headers={'Idempotency-Key': 'beta-unread'}) as reply:
            assert reply.status_code == 200
        assert reply.is_closed and not reply.http_response.is_stream_consumed
        record['unread'] = True
        observe('created')
        recovered = reader.recover_stored_response(client, base, key='beta-unread',
                                                    capabilities=caps, **aliases)
        store('recovered', recovered)
        rid = recovered.id
        store('retrieved', reader.retrieve_stored_response(client, base, response_id=rid, **aliases))
        store('late_cancel', reader.cancel_background_response(client, base, response_id=rid, **aliases))
        with sdk('beta') as other:
            try:
                reader.retrieve_stored_response(other, base, response_id=rid, **aliases)
            except openai.NotFoundError:
                pass
            else:
                raise AssertionError('Leaked cross-tenant response')
            try:
                reader.recover_stored_response(other, base, key='beta-unread', capabilities=caps, **aliases)
            except openai.ConflictError as error:
                assert error.code == 'stored_write_outcome_unknown'
                record['foreign_key'] = error.code
            else:
                raise AssertionError('Leaked cross-tenant receipt')
        observe('read_back')
        streamed = dict(base, stream=True, stream_options={'include_obfuscation': False})
        second = prefix(client, streamed, 'beta-zero', 'zero')
    observe('disconnected')
    bind()
    with sdk('alpha') as client:
        cursor = reader.ResponseStreamCursor(second, 0)
        resumed = reader.resume_stored_response(client, streamed, cursor=cursor, **aliases)
        store('resumed', resumed)
        record.update(sequence=cursor.sequence_number, terminal=cursor.terminal)
        store('full', reader.retrieve_stored_response(client, streamed, response_id=second, **aliases))
        observe('reconnected')
        long = dict(streamed, max_output_tokens=512,
                    input='Count from 1 to 500. Write every number on its own line. Begin immediately.')
        third = prefix(client, long, 'beta-cancel', 'partial', True)
        observe('active', idle=False)
        store('cancel', reader.cancel_background_response(client, long, response_id=third, **aliases))
        observe('cancelled')
        store('confirmed', reader.retrieve_stored_response(client, long, response_id=third, **aliases))
        observe('confirmed')
