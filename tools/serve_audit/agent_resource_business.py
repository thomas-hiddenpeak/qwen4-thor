"""Exercise a release-record vault, its write-only credential and a linked Agent session."""
from copy import deepcopy
import hashlib
import json
import re
import secrets
from urllib.parse import parse_qsl

from .agent_registry_business import GENERIC, METHODS, MODEL, projection, reader
from .producer_sdk_evidence import require


COLLECTIONS = {'sessions': '/agents/sessions', 'vaults': '/vaults',
               'credentials': '/vaults/{vault_id}/credentials'}
PARAMETERS = {'sessions': 'session_id', 'vaults': 'vault_id', 'credentials': 'credential_id'}
TOKENS = ('<write-only:create>', '<write-only:rotate>')
DESTINATION = 'https://records.example.test/mcp'


def query_items(values):
    pairs = []
    for key, value in values.items():
        if key == 'metadata':
            pairs.extend((f'metadata[{name}]', field) for name, field in value.items())
        else:
            pairs.append((key, str(value)))
    return sorted(pairs)


def scenario(sdk, release, exchange, catalog, contract=None):
    rows, traces = [], set()
    ids = {}
    source = {'版本': str(release), '客户端': sdk}
    updated = dict(source, 阶段='已复核\n')
    missing = dict(updated, 阶段='已复核\t')

    def call(resource, op, fields=None, *, role='owner', denied=False):
        fields = fields or {}
        collection = COLLECTIONS[resource]
        keyed = op in ('retrieve', 'update', 'delete')
        schema = collection + ('/{' + PARAMETERS[resource] + '}' if keyed else '')
        path = schema.format_map({name: ids[k] for k, name in PARAMETERS.items() if k in ids})
        cmd = dict(resource=resource, op=op, role=role, fields=fields, path=path, verb=METHODS[op],
                   vault_id=ids.get('vaults'), ident=ids[resource] if keyed else None)
        response = exchange(cmd)
        raw, parsed = response['wire'], response['projection']
        status = 404 if denied else 201 if op == 'create' else 200
        require((raw['method'], raw['path'], raw['status'], raw['mime'], raw['role'], raw['beta']) ==
                (cmd['verb'], '/v1' + path, status, 'application/json', role, 'agents=v1'),
                f'{sdk} {resource}.{op} wire target, status, selector or tenant differs')
        require(raw['trace'] and raw['trace'] not in traces, 'Missing or repeated request ID')
        traces.add(raw['trace'])
        payload = fields if cmd['verb'] == 'POST' else None
        query = query_items(fields) if cmd['verb'] == 'GET' else []
        require(raw['body'] == payload and sorted(parse_qsl(raw['query'], keep_blank_values=True,
                strict_parsing=True)) == query, f'{sdk} {resource}.{op} request fields differ')
        require(catalog.match(raw, client=sdk) == (cmd['verb'], schema), 'Unexpected Agent operation')
        value = raw['reply']
        if contract:
            require(contract.check(raw, value, client=sdk) == (cmd['verb'], schema, 'operation'),
                    'Agent resource response failed its OpenAPI operation')
        if denied:
            require(value['error']['code'] == 'object_not_found', 'Unexpected inaccessible record error')
        require(parsed == projection(None if denied else value), 'SDK projection differs from HTTP')
        rows.append(dict(raw, schema=schema, sdk_projection=parsed))
        return value

    def listing(resource, meta, expected, *, role='owner', status='active'):
        fields = dict(metadata=meta, limit=1)
        if resource != 'sessions':
            fields['status'] = status
        result = call(resource, 'list', fields, role=role)
        ident = expected['id'] if expected else None
        require(result['object'] == 'list' and result['has_more'] is False and
                result['first_id'] == result['last_id'] == ident and
                result['data'] == ([expected] if expected else []),
                f'{sdk} {resource} filtered list or cursor differs')

    vault = call('vaults', 'create', dict(name='Release records', metadata=source))
    ids['vaults'] = vault['id']
    require(vault['object'] == 'vault' and vault['name'] == 'Release records' and
            vault['metadata'] == source and call('vaults', 'retrieve') == vault, 'Created vault differs')
    call('vaults', 'retrieve', role='peer', denied=True)
    vault = call('vaults', 'update', dict(name='Verified release records', metadata=updated))
    require(vault['id'] == ids['vaults'] and vault['metadata'] == updated and
            vault['name'] == 'Verified release records', 'Vault update did not persist')
    listing('vaults', updated, vault)
    listing('vaults', missing, None)
    listing('vaults', updated, None, role='peer')

    public_auth = dict(type='static_bearer', mcp_server_url=DESTINATION)
    cred = call('credentials', 'create', dict(name='Project reader', metadata=source,
                                               auth=dict(public_auth, token=TOKENS[0])))
    ids['credentials'] = cred['id']
    require(cred['object'] == 'vault.credential' and cred['vault_id'] == vault['id'] and
            cred['metadata'] == source and cred['auth'] == public_auth and
            call('credentials', 'retrieve') == cred, 'Initial credential projection differs')
    call('credentials', 'retrieve', role='peer', denied=True)
    cred = call('credentials', 'update', dict(auth=dict(type='static_bearer', token=TOKENS[1]),
                                              metadata=updated))
    require(cred['id'] == ids['credentials'] and cred['auth'] == public_auth and
            cred['metadata'] == updated and call('credentials', 'retrieve') == cred,
            'Rotated credential projection or read-back differs')
    listing('credentials', updated, cred)
    listing('credentials', missing, None)
    call('credentials', 'list', dict(metadata=updated, limit=1, status='active'), role='peer', denied=True)

    session = call('sessions', 'create', dict(agent=dict(model=MODEL, reasoning=dict(effort='none')),
                   environment=dict(type='openai_hosted', files=[]), vault_ids=[vault['id']], metadata=source))
    ids['sessions'] = session['id']
    require(session['object'] == 'agent.session' and session['status'] == 'idle' and
            session['vault_ids'] == [vault['id']] and session['metadata'] == source and
            call('sessions', 'retrieve') == session, 'Session no longer binds the release vault')
    call('sessions', 'retrieve', role='peer', denied=True)
    session = call('sessions', 'update', dict(metadata=updated, review='auto_review'))
    require(session['id'] == ids['sessions'] and session['metadata'] == updated and
            session['vault_ids'] == [vault['id']] and session['review'] == 'auto_review' and
            call('sessions', 'retrieve') == session, 'Session read-after-update differs')
    listing('sessions', updated, session)
    listing('sessions', missing, None)
    listing('sessions', updated, None, role='peer')

    for resource, obj, record in (('sessions', 'agent.session', session),
                                  ('credentials', 'vault.credential', cred), ('vaults', 'vault', vault)):
        require(call(resource, 'delete') == dict(id=record['id'], object=obj + '.deleted', deleted=True),
                'Deletion response differs for ' + obj)
        if resource == 'sessions':
            call(resource, 'retrieve', denied=True)
        else:
            listing(resource, updated, None)
            listing(resource, updated, record, status='archived')
    require(len(rows) == 31 and len(set(ids.values())) == 3, 'Incomplete resource lifecycle')
    return dict(sdk=sdk, mode='generic' if sdk in GENERIC else 'resource',
                release=release, ids=ids, requests=rows)


def exercise_actor(sdk, runtime, cfg, release, errors, contract):
    tokens = {label: secrets.token_hex(32) for label in TOKENS}
    with reader(sdk, runtime, cfg, errors) as send:
        def exchange(command):
            actual = deepcopy(command)
            auth = actual['fields'].get('auth', {})
            label = auth.get('token')
            if label in tokens:
                auth['token'] = tokens[label]
            result = send(actual)
            raw = result['wire']
            if label in tokens:
                require(raw['body'] == actual['fields'], 'SDK changed the write-only credential')
                raw['body']['auth']['token'] = label
            require(all(secret not in json.dumps(result) for secret in tokens.values()),
                    'A write-only credential appeared in a public record')
            return dict(wire=raw, projection=projection(result['parsed']))
        actor = scenario(sdk, release, exchange, contract.catalog, contract)
    actor['write_only_sha256'] = [hashlib.sha256(v.encode()).hexdigest() for v in tokens.values()]
    return actor


def verify_actor(actor, sdk, catalog, contract=None):
    saved = iter(actor['requests'])

    def replay(_):
        row = next(saved)
        return dict(wire={k: v for k, v in row.items() if k not in ('schema', 'sdk_projection')},
                    projection=row['sdk_projection'])

    rebuilt = scenario(sdk, actor['release'], replay, catalog, contract)
    fingerprints = actor['write_only_sha256']
    require(len(fingerprints) == len(set(fingerprints)) == 2 and
            all(re.fullmatch(r'[0-9a-f]{64}', v) for v in fingerprints), 'Invalid token fingerprints')
    require(next(saved, None) is None and actor == dict(rebuilt, write_only_sha256=fingerprints),
            'Extra, modified or misattributed Agent resource exchange')
    return rebuilt['requests']
