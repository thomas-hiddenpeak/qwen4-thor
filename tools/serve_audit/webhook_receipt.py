"""Check stored Webhook HTTP replies and the signed callback attached to each test."""
import hashlib
import json
import re
from urllib.parse import parse_qsl, urlsplit

from .producer_sdk_evidence import require


def verify(actor, sdk, events):
    mode = 'generic' if sdk in ('python-2.8.1','python-2.33.0','node-6.34.0') else 'resource'
    require((actor['sdk'], actor['mode']) == (sdk, mode), 'Webhook SDK identity differs')
    rows = actor['requests']
    require(len(rows) == 20, 'Unexpected Webhook lifecycle length')
    first, second = actor['endpoint'], actor['other']
    require(all(re.fullmatch(r'whe_[0-9a-f]+', ident) for ident in (first, second)) and first != second,
            'Invalid Webhook object IDs')
    subscriber = urlsplit(actor['subscriber'])
    require(subscriber.scheme == 'https' and subscriber.hostname == '127.0.0.1' and subscriber.port
            and not any((subscriber.username,subscriber.password,subscriber.query,subscriber.fragment))
            and subscriber.path == '/events/'+sdk, 'Unexpected TLS subscriber')
    ids = [r['trace'] for r in rows]
    require(all(isinstance(t,str) and re.fullmatch(r'\S+',t) for t in ids)
            and len(set(ids)) == len(ids), 'Missing or duplicated Webhook request ID')
    require('whsec_' not in json.dumps(actor), 'One-time signing key in portable evidence')
    collection = '/webhook_endpoints'
    detail = collection+'/{webhook_endpoint_id}'

    def call(i, verb, template, ident=None, *, query=(), tenant='owner', missing=False, secret=False):
        row = rows[i]
        path = template.replace('{webhook_endpoint_id}', ident or '')
        require((row['method'],row['path'],row['schema'],row['status'],row['mime'],row['tenant']) ==
                (verb,'/v1'+path,template,404 if missing else 200,'application/json',tenant),
                'Wrong Webhook target, tenant, method or HTTP outcome')
        require(sorted(parse_qsl(row['query'],strict_parsing=True,keep_blank_values=True)) == sorted(query),
                'Wrong Webhook page or cursor')
        for field in ('signing_secret_sha256','full_reply_sha256'):
            require((field in row) == secret and (not secret or re.fullmatch(r'[0-9a-f]{64}',row[field])),
                    'Unexpected key-bearing response fingerprint')
        body = row['reply']
        if missing:
            require(set(body) == {'error'} and body['error']['code'] == 'object_not_found',
                    'Expected a missing or foreign endpoint')
        return body

    def page(body, values, more):
        require(body['object'] == 'list' and body['data'] == values and body['has_more'] is more,
                'Webhook listing contents or pagination differ')
        first_id, last_id = (values[0]['id'],values[-1]['id']) if values else (None,None)
        require((body['first_id'],body['last_id']) == (first_id,last_id),
                'Webhook cursor does not identify the returned endpoints')

    require(call(0,'GET','/webhook_event_types') == {'object':'list','data':events},
            'Published Webhook event catalogue differs')
    def created(i, ident, name, event):
        body = call(i,'POST',collection,secret=True)
        require(body['id'] == ident and body['object'] == 'webhook_endpoint' and body['name'] == name
                and body['event_types'] == [event] and body['url'] == actor['subscriber']
                and len(body['signing_secret_hint']) > 1 and body['created_at'] > 0, 'Wrong new endpoint')
        return body
    original = created(1,first,'Project release results','response.completed')
    require(call(2,'GET',detail,first) == original, 'Stored endpoint changed after creation')
    call(3,'GET',detail,first,tenant='peer',missing=True)
    page(call(4,'GET',collection,tenant='peer'),[],False)
    other = created(5,second,'Batch release results','batch.failed')
    first_page = call(6,'GET',collection,query=[('limit','1')])
    returned = first_page['data']
    require(len(returned) == 1 and returned[0] in (original,other), 'Missing first endpoint')
    page(first_page,returned,True)
    following = other if returned[0] == original else original
    page(call(7,'GET',collection,query=[('limit','1'),('after',returned[0]['id'])]),[following],False)
    updated = call(8,'POST',detail,first)
    require(updated == dict(original, name='Verified project release', updated_at=updated['updated_at'])
            and updated['updated_at'] >= original['updated_at'], 'Unexpected Webhook update')
    first_key, rollover, current = [rows[i]['signing_secret_sha256'] for i in (1,10,12)]
    require(len({first_key,rollover,current,rows[5]['signing_secret_sha256']}) == 4,
            'Webhook endpoint or rotation reused a key')
    require(len(actor['deliveries']) == 3, 'Missing signed sample')
    seen = set()
    for i, (index, status, accepted, revoked) in enumerate([
            (9,202,[first_key],[]), (11,429,[rollover,first_key],[]), (13,200,[current,first_key],[rollover])]):
        if i:
            rotated = call(index-1,'POST',detail+'/rotate_secret',first,secret=True)
            require(rotated['id'] == first and rotated['url'] == actor['subscriber']
                    and rotated['event_types'] == original['event_types'], 'Wrong rotated endpoint')
        body = call(index,'POST',detail+'/test',first)
        require(body == dict(object='webhook_endpoint.test',event_type='response.completed',success=True,
                             status_code=status,webhook_endpoint_id=first), 'Subscriber status was lost')
        delivery = actor['deliveries'][i]
        raw = delivery['payload']
        event = json.loads(raw)
        require(hashlib.sha256(raw.encode()).hexdigest() == delivery['payload_sha256']
                and event['id'] == delivery['event'] and event['object'] == 'event'
                and event['type'] == delivery['type'] == 'response.completed'
                and event['data']['id'] == delivery['resource'] and event['id'].startswith('evt_')
                and event['data']['id'].startswith('resp_test_') and event['id'] not in seen
                and delivery['timestamp'].isdigit(), 'Signed Webhook event identity differs')
        seen.add(event['id'])
        require(delivery['subscriber_status'] == status and delivery['request_trace'] == rows[index]['trace']
                and delivery['accepted_sha256'] == accepted and delivery['revoked_sha256'] == revoked
                and delivery['accepted'] == len(accepted) and delivery['rejected'] == 1+len(revoked),
                'Signing-key rotation or signature counterexample differs')
    call(14,'DELETE',detail,first,tenant='peer',missing=True)
    for i, ident in ((15,first),(17,second)):
        require(call(i,'DELETE',detail,ident) == dict(id=ident,object='webhook_endpoint.deleted',deleted=True),
                'Wrong deleted endpoint')
        call(i+1,'GET',detail,ident,missing=True)
    page(call(19,'GET',collection),[],False)
    return rows
