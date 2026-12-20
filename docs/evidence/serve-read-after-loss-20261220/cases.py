"""Derive one-time checks from archived HTTP resources, without any service access."""
import json
from pathlib import Path
import runpy

ROOT = Path(__file__).resolve().parent.parent
ROUTES = {
    'delete': ('DELETE', '/v1/responses/{response_id}?beta=true', '/v1/responses/{response_id}?beta=true'),
    'vector': ('POST', '/v1/vector_stores/{vector_store_id}/search', '/v1/vector_stores/{vector_store_id}'),
}


def fixtures():
    control = runpy.run_path(str(ROOT/'serve-response-control-targets-20261218/cases.py'))['fixtures']()
    original = next(i for i in control['rows'] if i['name'] == 'retrieve')
    response = json.loads(original['raw'])
    stores = json.loads((ROOT/'serve-vector-batch-presentation-20261130/capacity.json').read_bytes())
    store = next(i for i in stores['roles']['primary']['sdk']['exchanges']
                 if i['wire']['path'] == '/v1/vector_stores')['parsed']
    assert response['id'] == original['response_id'] and response['status'] == 'completed'
    assert store['status'] == 'completed' and store['expires_at'] is None
    cases = []
    for group, data in [('delete', response), ('vector', store)]:
        vector = group == 'vector'
        target = ROUTES[group][1].format(response_id=data['id'], vector_store_id=data['id'])

        def add(name, reply, result='reject', fault=200, multi=False):
            cases.append(dict(group=group, id=data['id'], target=target, name=group + '/' + name,
                              request={'query': 'fixture'} if vector else original['body'],
                              reply=reply, result=result, fault=fault, multi=multi))

        add('original', data, 'activity' if vector else 'visible')
        add('wrong-id', dict(data, id=data['id'] + '_other'))
        add('wrong-object', dict(data, object='other'))
        if vector:
            at = data['last_active_at'] + 20

            def policy(days):
                return dict(data, expires_after={'anchor': 'last_active_at', 'days': days},
                            last_active_at=at, expires_at=at + days * 86400)
            add('no-expiry', dict(data, expires_after=None), 'activity')
            add('indexing', dict(policy(1), status='in_progress'), 'activity')
            add('expired', dict(policy(365), status='expired'), 'activity')
            add('updated', policy(3), 'activity')
            add('status', dict(data, status='unknown'))
            add('no-policy', dict(data, status='expired'))
            add('missing-expiry', {k: v for k, v in data.items() if k != 'expires_at'})
            add('unbound-expiry', dict(data, expires_at=at + 10))
            add('stale', dict(data, last_active_at=data['created_at'] - 1))
            add('zero', dict(data, created_at=0))
            add('bool', dict(data, created_at=True))
            add('null', dict(data, last_active_at=None))
            add('unsafe', dict(data, last_active_at=2**53))
            add('wrong-anchor', dict(policy(1), expires_after=dict(anchor='created_at', days=1)))
            add('extra', dict(policy(1), expires_after=dict(anchor='last_active_at', days=1, other=0)))
            add('invalid-expiry', dict(policy(1), expires_at=at + 86401))
            add('zero-days', policy(0))
            add('year-plus', policy(366))
            add('bool-days', policy(True))
            add('partial', data, fault=206)
            add('duplicate', data)
            cases[-1]['wire'] = '{"last_active_at":0,' + json.dumps(data)[1:]
        else:
            add('multi', data, 'visible', multi=True)
            add('mismatch', dict(data, model='other'))
            for status in ('queued', 'in_progress'):
                pending = dict(data, status=status, completed_at=None, output=[], usage=None)
                add(status, pending, status, multi=status == 'queued')
            add('invalid-queued', dict(data, status='queued'))
        for code in (307, 308, 401, 404, 429, 503, 'lost'):
            add(str(code), dict(error=dict(message='fixture')), 'unknown', code, not vector and code == 404)
    return cases
