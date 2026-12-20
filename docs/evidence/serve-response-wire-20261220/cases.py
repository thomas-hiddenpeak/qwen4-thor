"""Keep the original successful wire payload intact except for named faults."""
import json
import runpy


def fixtures(evidence):
    source = runpy.run_path(str(evidence/'serve-response-control-targets-20261218/cases.py'))['fixtures']()
    rows = []
    caps = dict(source['capabilities'])
    caps['application_state'] = dict(stored_write_receipts=dict(
        header='Idempotency-Key', match='same_client_key_target_and_body',
        post_paths=['/v1/conversations'], lookup_field='q4t_replay_only',
        lookup_value=True, missing_receipt='stored_write_outcome_unknown'))
    for action in ('retrieve', 'recover', 'cancel', 'conversation'):
        for beta in (False, True):
            if action == 'conversation':
                if beta:
                    continue
                rid = 'conv_fixture'
                request = {}
                raw = json.dumps(dict(object='conversation', id=rid, created_at=1, metadata={}))
            else:
                original = next(r for r in source['rows'] if r['name'] == action)
                request, raw, rid = original['body'], original['raw'], original['response_id']
                assert json.loads(raw)['status'] == 'completed'

            def add(name, payload=raw, status=200, outcome='protocol', **headers):
                rows.append(dict(name=('beta-' if beta else '')+action+'/'+name, action=action, beta=beta,
                                 request=request, raw=payload, id=rid, status=status, headers=headers, result=outcome))

            add('original', outcome='ok')
            add('exact-length', outcome='ok', **{'content-length': str(len(raw.encode()))})
            if action != 'conversation':
                body = json.loads(raw)
                body.update(status='queued', output=[], completed_at=None, usage=None)
                add('pending', json.dumps(body), outcome='pending')
            for code in (202, 206):
                add(str(code), status=code)
            add('range', **{'content-range': 'bytes 0-9/10'})
            add('type', **{'content-type': 'text/plain'})
            add('length', **{'content-length': str(len(raw.encode())+1)})
            add('encoding', '{"other":"@invalid@",'+raw[1:])
            add('nested', '{"additional":[{"field":0,"fi\\u0065ld":1}],'+raw[1:])
            for name in ('id', 'object', 'model', 'status') if action != 'conversation' else ('id', 'object'):
                add('duplicate-'+name, '{"'+name+'":"other",'+raw[1:])
            add('escaped-id', '{"\\u0069d":"other",'+raw[1:])
            for code in (401, 404, 503):
                add(str(code), '{"error":{"message":"fixture"}}', code, str(code))
    prior = runpy.run_path(str(evidence/'serve-sdk-beta-recovery-20261219/cases.py'))['fixtures']()
    for event in prior['rows']:
        if event['name'] not in ('stream', 'stream-regular', 'resume-zero', 'resume-regular'):
            continue
        for fault, status in [('ok', 200), ('type', 200), ('range', 200), ('202', 202), ('206', 206)]:
            headers = {'content-type': 'text/plain' if fault == 'type' else 'text/event-stream; charset=utf-8'}
            if fault == 'range':
                headers['content-range'] = 'bytes 0-9/10'
            rows.append(dict(name=event['name']+'/'+fault, action=event['action'], beta=event['beta'],
                             id=event['id'], request=event['body'], raw=event['raw'], position=event.get('position'),
                             status=status, headers=headers, result='ok' if fault == 'ok' else 'protocol'))
    # Use streams even for JSON in these cases. Constructing a bytes
    # response would make httpx supply the missing length automatically.
    for sample in list(rows):
        if sample['name'] not in ('retrieve/original', 'conversation/original', 'stream/ok', 'resume-zero/ok'):
            continue

        def add_headers(name, result='protocol', **headers):
            rows.append(dict(sample, name=sample['name'].partition('/')[0]+'/'+name, result=result,
                             no_auto_length=True, headers={**sample['headers'], **headers}))

        add_headers('unknown', **{'content-encoding':'unknown'})
        add_headers('empty', **{'content-encoding':''})
        add_headers('unknown-chunked', **{'content-encoding':'unknown', 'transfer-encoding':'chunked'})
        add_headers('unknown-sized', **{'content-encoding':'unknown',
                                        'content-length':str(len(sample['raw'].encode()))})
        add_headers('chunked', 'ok', **{'transfer-encoding':'chunked'})
        if sample['action'] in ('retrieve', 'conversation'):
            add_headers('uppercase', 'ok', **{'content-type':'Application/JSON'})
            add_headers('space', 'ok', **{'content-type':'application/json ; charset=utf-8'})
    return dict(rows=rows, capabilities=caps)
