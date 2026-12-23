"""Exercise vector-store expiration projections with a strict local OpenAI SDK."""
from contextlib import ExitStack
import json
import ssl
import sys
import time
from urllib.parse import urlsplit

import openai


def exercise(config):
    base = urlsplit(config['base'])
    if (base.scheme not in ('http', 'https') or base.hostname != '127.0.0.1' or base.path != '/v1'
            or base.port is None or base.username or base.password or base.fragment or base.query):
        raise ValueError('Expected a private acceptance endpoint')
    interval = config.get('request_interval', 0)
    if type(interval) not in (int, float) or not 0 <= interval <= 1:
        raise ValueError('Invalid acceptance request interval')
    rows = []
    step = config['step']
    limit = {'seed': 3, 'verify': 15, 'client': 5, 'cleanup': 3}[step]

    def capture(owner):
        def hook(response):
            req = response.request
            if len(rows) >= limit or req.url.port != base.port or req.url.host != base.hostname:
                raise ValueError('Unexpected SDK request')
            rows.append(dict(method=req.method, path=req.url.path, query=list(req.url.params.multi_items()),
                             body=json.loads(req.content) if req.content else None, owner=owner,
                             status=response.status_code, trace=response.headers['x-request-id'],
                             response=json.loads(response.read())))
            if interval:
                time.sleep(interval)
        return hook

    def policy(store, days):
        data = store.model_dump(exclude_unset=True)
        if days is None:
            if config.get('legacy_seed') and step == 'seed':
                assert 'expires_after' in data and data['expires_after'] is None
            else:
                assert 'expires_after' not in data
            assert 'expires_at' in data and data['expires_at'] is None
        else:
            assert data['expires_after'] == dict(anchor='last_active_at', days=days)
            assert data['expires_at'] == data['last_active_at'] + days * 86400
        return data

    def reject_null_create(stores):
        try:
            stores.create(expires_after=None)
        except openai.BadRequestError as exc:
            assert exc.status_code == rows[-1]['status'] == 400
            assert rows[-1]['response']['error']['param'] == 'expires_after'
        else:
            raise ValueError('Create accepted an explicit null expiration policy')

    with ExitStack() as stack:
        def client(name):
            verify = ssl.create_default_context(cafile=config['ca']) if base.scheme == 'https' else True
            transport = openai.DefaultHttpxClient(verify=verify, trust_env=False, follow_redirects=False,
                                                  event_hooks={'response': [capture(name)]})
            return stack.enter_context(openai.OpenAI(api_key=config[name], base_url=config['base'],
                timeout=25, max_retries=0, _strict_response_validation=True, http_client=transport))

        stores = client('alpha').vector_stores
        if step == 'seed':
            first = stores.create(name='Project acceptance records')
            assert policy(first, None) == rows[-1]['response']
            second = stores.create(name='Project release records', expires_after=dict(anchor='last_active_at', days=3))
            assert policy(second, 3) == rows[-1]['response']
            items = stores.list(limit=10)
            by_id = {s.id: s for s in items.data}
            assert by_id.keys() == {first.id, second.id}
            for key, days in [(first.id, None), (second.id, 3)]:
                assert policy(by_id[key], days) in rows[-1]['response']['data']
            ids = [first.id, second.id]
        elif step == 'cleanup':
            ids = config['ids']
            for store_id in ids:
                assert stores.delete(store_id).deleted is True
            assert stores.list(limit=10).data == []
        elif step == 'client':
            ids = config['ids']
            first, second = ids
            assert policy(stores.retrieve(first), None) == rows[-1]['response']
            days = config['days']
            active = stores.update(first, expires_after=dict(anchor='last_active_at', days=days))
            assert policy(active, days) == rows[-1]['response']
            entries = stores.list(limit=10)
            assert {s.id for s in entries.data} == set(ids)
            for store in entries.data:
                assert policy(store, days if store.id == first else 3) in rows[-1]['response']['data']
            assert policy(stores.update(first, expires_after=None), None) == rows[-1]['response']
            reject_null_create(stores)
        else:
            ids = config['ids']
            first, second = ids
            assert policy(stores.retrieve(first), None) == rows[-1]['response']
            assert policy(stores.retrieve(second), 3) == rows[-1]['response']
            assert policy(stores.update(second, expires_after=None), None) == rows[-1]['response']
            active = stores.update(first, expires_after=dict(anchor='last_active_at', days=1))
            assert policy(active, 1) == rows[-1]['response']
            result = stores.list(limit=10)
            assert {s.id for s in result.data} == set(ids)
            for store in result.data:
                assert policy(store, 1 if store.id == first else None) in rows[-1]['response']['data']
            assert policy(stores.update(first, expires_after=None), None) == rows[-1]['response']
            assert policy(stores.retrieve(first), None) == rows[-1]['response']
            assert policy(stores.retrieve(second), None) == rows[-1]['response']
            try:
                client('beta').vector_stores.retrieve(first)
            except openai.NotFoundError as exc:
                assert exc.status_code == rows[-1]['status'] == 404
            else:
                raise ValueError('Other client could read a vector store')
            for key in ids:
                assert stores.delete(key).deleted is True
            created = stores.create(name='New project records')
            assert policy(created, None) == rows[-1]['response']
            assert stores.delete(created.id).deleted is True
            reject_null_create(stores)
            assert stores.list(limit=10).data == []
    assert len(rows) == limit and len({r['trace'] for r in rows}) == limit
    return dict(step=step, ids=ids, sdk=openai.__version__, rows=rows)


if __name__ == '__main__':
    print(json.dumps(exercise(json.load(sys.stdin))))
