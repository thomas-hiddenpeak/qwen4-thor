"""Verify a vector store's expiry policy through both capacity and recovery handoffs."""
from pathlib import Path
import time

from tools.serve_recovery import profile_live_reuse as history, profile_record
from tools.serve_responses import environment_lifecycle_profiles as lifecycle
from tools.serve_service import package

ROOT = lifecycle.ROOT
KEY = 'vector_store_expiration'
RECEIPT = 'vector-store-expiration.json'
DIRECTORY = ROOT/'docs/evidence/serve-vector-store-expiration-20261129'
PROOF = DIRECTORY/'device.json'
WIRE = DIRECTORY/'device-requests.json'
SOURCES = (Path(__file__), PROOF, WIRE)
STORES = '/v1/vector_stores'
TITLE = 'Project release records'
DAYS = 3
POLICY = dict(anchor='last_active_at', days=DAYS)
CALLS = 11


def store_view(store, ident, enabled):
    package.require(store['object'] == 'vector_store' and store['id'] == ident
                    and store['name'] == TITLE and type(store['created_at']) is int,
                    'Unexpected project vector store')
    if enabled:
        last = store['last_active_at']
        package.require(type(last) is int and last >= store['created_at']
                        and type(store['expires_at']) is int
                        and store['expires_at'] == last + DAYS * 86400
                        and package.same_json(store['expires_after'], POLICY),
                        'Expiry policy or its computed deadline differs')
    else:
        package.require('expires_after' not in store and store['expires_at'] is None,
                        'An unconfigured vector store must omit expires_after')


def open_store(call):
    store = call('POST', STORES, dict(name=TITLE))
    ident = store['id']
    package.require(isinstance(ident, str) and ident.startswith('vs_'), 'Missing vector store ID')
    store_view(store, ident, False)
    active = call('POST', STORES+'/'+ident, dict(expires_after=POLICY))
    store_view(active, ident, True)
    package.require(active['created_at'] == store['created_at'], 'Updating a policy changed the creation time')
    return dict(id=ident, created_at=active['created_at'], expires_at=active['expires_at'])


def finish_store(call, saved):
    ident = saved['id']
    url = STORES+'/'+ident
    for enabled in (True, False):
        if not enabled:
            updated = call('POST', url, dict(expires_after=None))
            store_view(updated, ident, False)
        item = call('GET', url)
        store_view(item, ident, enabled)
        package.require(item['created_at'] == saved['created_at']
                        and (not enabled or item['expires_at'] == saved['expires_at']),
                        'The stored identity or original deadline changed')
        page = call('GET', STORES+'?limit=10')
        package.require(page['object'] == 'list' and len(page['data']) == 1
                        and package.same_json(page['data'][0], item),
                        'List and retrieve disagree about the owned store')
    bad = call('POST', STORES, dict(expires_after=None), expected=400)
    error = bad['error']
    package.require(error['param'] == 'expires_after' and error['code'] == 'invalid_request',
                    'A null policy on create lacks the field error')
    foreign = call('GET', url, client='beta', expected=404)
    package.require(foreign['error']['code'] == 'object_not_found', 'Foreign store was visible')
    deleted = call('DELETE', url)
    package.require(package.same_json(deleted, dict(id=ident, object='vector_store.deleted', deleted=True)),
                    'Unexpected vector store deletion result')
    missing = call('GET', url, expected=404)
    package.require(missing['error']['code'] == 'object_not_found', 'Deleted store was visible')


def check(rows):
    package.require(len(rows) == CALLS, 'Incomplete vector store transaction')
    iterator = iter(rows)

    def replay(method, path, body=None, *, client='alpha', expected=200):
        row = next(iterator)
        package.require((row['method'], row['path'], row['client'], row['status']) ==
                        (method, path, client, expected) and package.same_json(row['body'], body),
                        'Vector store scope, request or status differs')
        return row['response']

    saved = open_store(replay)
    finish_store(replay, saved)
    return saved


def business(stage):
    rows = []

    def call(method, path, body=None, *, client='alpha', expected=200):
        stage.budget(KEY)
        status, response = stage.api(method, path, client=client, body=body)
        rows.append(dict(method=method, path=path, body=body, client=client,
                         status=status, response=response))
        package.save(stage.out/RECEIPT, rows)
        package.require(status == expected, f'Unexpected HTTP {status} for {method} {path}')
        time.sleep(.2)  # The registered gateway admits five requests per client per second.
        return response

    stage.same_model()
    finish_store(call, open_store(call))
    check(rows)
    stage.same_model()


def prepare(out, build, deployment):
    proof = package.read(PROOF)
    package.require(proof['status'] == 'PASS_NATIVE_TLS_VECTOR_EXPIRATION'
                    and proof['candidate']['candidate'] == package.sha(build/'q4t')
                    and proof['ingress'] == package.sha(build/'q4t-ingress')
                    and proof['business']['requests'] == 18 and proof['wire_sha256'] == package.sha(WIRE),
                    'Vector store device acceptance differs from the selected binaries')
    lifecycle.prepare_from_manifest(out, build, deployment, proof['predecessor_manifest'],
                                    history.ENVIRONMENT_FILE_PAGE_REVIEWED, KEY, SOURCES)
    for role in ('primary', 'light'):
        path = out/role/'plan.json'
        plan = package.read(path)
        plan['limits'][KEY] = CALLS
        package.save(path, plan)


def verify(phase, plan, capabilities, current):
    proof = package.read(PROOF)
    prior_file = phase/'previous-profile.json'
    prior = profile_record.read(prior_file)
    change = plan[KEY]
    package.require(plan['limits'][KEY] == package.read(phase/'result.json')['counts'][KEY] == CALLS
                    and package.sha(prior_file) == change['previous'] == history.ENVIRONMENT_FILE_PAGE_REVIEWED[plan['name']]
                    and plan['selected_sha256'] == change['release'] == proof['predecessor_manifest']
                    and plan['binary_sha256'] == proof['candidate']['candidate'] and plan['ingress_sha256'] == proof['ingress']
                    and package.same_json(dict(prior['capabilities'], protocol_source_sha256=change['protocol']), capabilities)
                    and package.same_json(prior['capacity'], plan['capacity'])
                    and all(package.sha(p) == plan['sources'][str(p.relative_to(ROOT))] for p in SOURCES),
                    'Vector store capacity, source or predecessor differs')
    receipt = phase/RECEIPT
    check(package.read(receipt))
    before = prior['business']['live']['evidence_sha256']
    package.require(history.ENVIRONMENT_FILE_PAGE_RECEIPT in before, 'Missing prior environment page observations')
    return {**{k:v for k,v in before.items() if k not in current}, RECEIPT:package.sha(receipt)}
