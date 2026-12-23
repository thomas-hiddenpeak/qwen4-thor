"""Check the same two vector stores before and after a service generation change."""
import json
from pathlib import Path
import subprocess

from tools.serve_service import package


def check(observation, mode, previous=None):
    before = mode == 'prepare'
    package.require(mode in ('prepare', 'restore') and before == (previous is None)
                    and observation['sdk'] == '3.55.1'
                    and observation['step'] == ('seed' if before else 'verify'),
                    'Unexpected vector store SDK or handoff phase')
    ids = observation['ids']
    package.require(len(ids) == 2 and all(isinstance(v, str) and v.startswith('vs_') for v in ids)
                    and ids[0] != ids[1], 'Missing original store identities')
    rows = observation['rows']
    traces = [r['trace'] for r in rows]
    count = 3 if before else 15
    package.require(len(rows) == len(set(traces)) == count
                    and all(isinstance(t, str) and t for t in traces),
                    'Missing or duplicated vector SDK exchanges')
    iterator = iter(rows)
    root = '/v1/vector_stores'
    first, second = (root+'/'+key for key in ids)

    def packet(method, path, body=None, *, query=(), owner='alpha', status=200):
        row = next(iterator)
        package.require((row['method'], row['path'], row['owner'], row['status'])
                        == (method, path, owner, status)
                        and package.same_json(row['query'], list(query))
                        and package.same_json(row['body'], body),
                        'Vector store method, ID, scope, parameters or status differs')
        return row['response']

    def view(value, key, days):
        package.require(value['object'] == 'vector_store' and value['id'] == key
                        and type(value['created_at']) is int, 'Unexpected owned vector store')
        if days is None:
            package.require('expires_after' not in value and value['expires_at'] is None,
                            'Cleared expiration policy appeared in a store')
        else:
            last = value['last_active_at']
            package.require(type(last) is int and type(value['expires_at']) is int
                            and value['expires_at'] == last + days * 86400
                            and package.same_json(value['expires_after'], dict(anchor='last_active_at', days=days)),
                            'Expiration deadline differs from the policy')
        return value

    def list_pair(a, b):
        page = packet('GET', root, query=[['limit','10']])
        expected = {v['id']:v for v in (a,b)}
        package.require(page['object'] == 'list' and len(page['data']) == 2
                        and package.same_json({v['id']:v for v in page['data']}, expected),
                        'The list did not return the original store projections')

    clear = dict(expires_after=None)
    three = dict(expires_after=dict(anchor='last_active_at', days=3))
    if before:
        a = view(packet('POST', root, dict(name='Project acceptance records')), ids[0], None)
        b = view(packet('POST', root, dict(name='Project release records', **three)), ids[1], 3)
        list_pair(a,b)
        saved = dict(ids=ids, creation=[a['created_at'],b['created_at']], deadline=b['expires_at'])
    else:
        saved = previous['saved']
        package.require(saved['ids'] == ids and set(traces).isdisjoint(previous['traces']),
                        'The resumed SDK lost the original store or reused a request')
        a = view(packet('GET', first), ids[0], None)
        b = view(packet('GET', second), ids[1], 3)
        package.require([a['created_at'],b['created_at']] == saved['creation']
                        and b['expires_at'] == saved['deadline'], 'The original deadline changed across recovery')
        b = view(packet('POST', second, clear), ids[1], None)
        a = view(packet('POST', first, dict(expires_after=dict(anchor='last_active_at', days=1))), ids[0], 1)
        list_pair(a,b)
        view(packet('POST', first, clear), ids[0], None)
        view(packet('GET', first), ids[0], None)
        view(packet('GET', second), ids[1], None)
        inaccessible = packet('GET', first, owner='beta', status=404)
        package.require(inaccessible['error']['code'] == 'object_not_found', 'Cross-client store was readable')
        def remove(key):
            package.require(package.same_json(packet('DELETE',root+'/'+key),
                            dict(id=key, object='vector_store.deleted', deleted=True)), 'Store deletion differs')
        for key in ids:
            remove(key)
        new = packet('POST', root, dict(name='New project records'))
        key = new['id']
        package.require(isinstance(key,str) and key.startswith('vs_') and key not in ids,
                        'New store reused an old identity')
        view(new,key,None)
        remove(key)
        error = packet('POST', root, clear, status=400)['error']
        package.require(error['param'] == 'expires_after' and error['code'] == 'invalid_request',
                        'A null policy on create lost its field error')
        page = packet('GET', root, query=[['limit','10']])
        package.require(page['object'] == 'list' and page['data'] == [], 'Store cleanup incomplete')
    return dict(saved=saved, traces=traces)


def run_actor(directory, port, keys, mode, interpreter, previous, requests_per_second):
    package.require(type(requests_per_second) is int and requests_per_second > 0, 'Invalid gateway rate')
    config = dict(base=f'http://127.0.0.1:{port}/v1', alpha=keys['alpha'], beta=keys['beta'],
                  step='seed' if mode == 'prepare' else 'verify', request_interval=1/requests_per_second)
    if previous is not None:
        config['ids'] = previous['saved']['ids']
    actor = Path(__file__).with_name('vector_store_expiration_sdk.py')
    target = directory/(mode+'-actor.json')
    package.require(not target.exists(), 'Handoff already has an SDK receipt')
    proc = subprocess.run([interpreter, '-I', '-B', actor], input=json.dumps(config).encode(),
                          capture_output=True, timeout=100)
    if proc.returncode:
        error = proc.stderr
        for name in ('alpha','beta'):
            error = error.replace(keys[name].encode(), b'[redacted]')
        (directory/(mode+'-actor.stderr')).write_bytes(error)
        raise RuntimeError('Vector store SDK failed during '+mode)
    result = json.loads(proc.stdout)
    package.save(target, result)
    return check(result, mode, previous)
