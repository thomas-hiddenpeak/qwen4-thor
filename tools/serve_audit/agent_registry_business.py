"""Check Agent registry CRUD, cursor traversal and two authenticated tenants in each SDK."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import parse_qsl

from .producer_sdk_evidence import require


GENERIC = {'python-2.8.1', 'python-2.33.0', 'node-6.34.0'}
MODEL = 'qwen3.8-flash-next'
METHODS = {'create': 'POST', 'list': 'GET', 'next_page': 'GET',
           'update': 'POST', 'retrieve': 'GET', 'delete': 'DELETE'}


def projection(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(encoded).hexdigest()


@contextmanager
def reader(sdk, runtime, config, errors, *, node='node'):
    language, version = sdk.split('-', 1)
    script = Path(__file__).with_name('agent_registry_reader.py')
    command = ([runtime, '-I', '-B', script] if language == 'python'
               else [node, script.with_suffix('.mjs'), runtime])
    env = dict(os.environ, NODE_EXTRA_CA_CERTS=config['certificate'])
    env.pop('NODE_TLS_REJECT_UNAUTHORIZED', None)
    child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=errors, text=True, env=env)

    def exchange(message):
        child.stdin.write(json.dumps(message) + '\n')
        child.stdin.flush()
        line = child.stdout.readline()
        if not line:
            raise RuntimeError(f'{sdk} reader exited before returning a response')
        return json.loads(line)

    try:
        mode = 'generic' if sdk in GENERIC and config.get('family') != 'assistants' else 'resource'
        if config.get('family') in ('project-review', 'public-method'):
            mode = 'per-method'
        require(exchange(dict(config, version=version)) == dict(version=version, mode=mode),
                f'{sdk} version or Agent registry accessor differs')
        yield exchange
    finally:
        child.stdin.close()
        try:
            code = child.wait(5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            raise
        finally:
            child.stdout.close()
        if code:
            raise RuntimeError(f'{sdk} reader exited with status {code}')


def scenario(sdk, exchange, catalog, contract=None):
    rows, traces = [], set()

    def call(op, ident=None, fields=None, role='owner', missing=False):
        path = '/agents' + ('/' + ident if ident else '')
        verb, fields = METHODS[op], fields or {}
        reply = exchange(dict(op=op, verb=verb, path=path, fields=fields, ident=ident, role=role))
        raw = reply['wire']
        expected_status = 404 if missing else 201 if op == 'create' else 200
        require((raw['method'], raw['path'], raw['status'], raw['mime'], raw['role'], raw['beta']) ==
                (verb, '/v1' + path, expected_status, 'application/json', role, 'agents=v1'),
                f'{sdk} {op} wire target, selector, tenant or HTTP status differs')
        require(raw['trace'] and raw['trace'] not in traces, 'Repeated or empty Agent request ID')
        traces.add(raw['trace'])
        query = sorted((key, str(value)) for key, value in fields.items()) if verb == 'GET' else []
        require(sorted(parse_qsl(raw['query'], strict_parsing=True, keep_blank_values=True)) == query and
                raw['body'] == (fields if verb == 'POST' else None), 'Agent input or page cursor differs')
        schema = '/agents/{agent_id}' if ident else '/agents'
        require(catalog.match(raw, client=sdk) == (verb, schema), 'Unexpected Agent operation')
        value = raw['reply']
        if contract is not None:
            require(contract.check(raw, value, client=sdk) == (verb, schema, 'operation'),
                    'Agent response did not validate against its operation')
        if missing:
            require(value['error']['code'] == 'object_not_found', 'Unexpected inaccessible Agent error')
        expect = None if missing else value
        require(reply['projection'] == projection(expect), 'SDK projection differs from Agent HTTP response')
        rows.append(dict(raw, schema=schema, sdk_projection=reply['projection']))
        return value

    name = f'{sdk} release records'
    instructions = 'Read the registered release record.'
    tool = dict(type='function', name='read_release', description='Read the release record.',
                parameters=dict(type='object', properties={}, additionalProperties=False))
    create = dict(name=name, model=MODEL, instructions=instructions, tools=[tool],
                  metadata={'project': 'q4t', 'sdk': sdk})
    first = call('create', fields=create)
    ident = first['id']
    require(ident.startswith('agent_') and first['object'] == 'agent' and first['model'] == MODEL
            and first['name'] == name and first['instructions'] == instructions and first['metadata'] == create['metadata'],
            'Created registry record differs from submitted configuration')
    actual_tool, = first['tools']
    require(all(actual_tool.get(k) == v for k, v in tool.items()) and actual_tool['defer_loading'] is False,
            'Agent lookup tool definition or default differs')
    require(call('retrieve', ident) == first, 'Owner read did not return the created Agent')
    call('retrieve', ident, role='peer', missing=True)
    call('update', ident, fields={'name': 'foreign write'}, role='peer', missing=True)
    call('delete', ident, role='peer', missing=True)
    require(call('list', role='peer')['data'] == [], 'Foreign SDK listed the owned Agent')

    sibling = call('create', fields=dict(model=MODEL, name=name + ' sibling'))
    other = sibling['id']
    require(other.startswith('agent_') and other != ident, 'Second Agent has invalid or reused ID')
    page_args = dict(order='asc', limit=1)
    first_page = call('list', fields=page_args)
    entry, = first_page['data']
    cursor = entry['id']
    require(first_page['has_more'] is True and first_page['first_id'] == first_page['last_id'] == cursor,
            'First Agent page cursor or continuation differs')
    second_page = call('next_page', fields=dict(page_args, after=cursor))
    last, = second_page['data']
    require(second_page['has_more'] is False and second_page['first_id'] == second_page['last_id'] == last['id']
            and {cursor, last['id']} == {ident, other}
            and {v['id']: v for v in (entry, last)} == {ident: first, other: sibling},
            'Agent pages omit, repeat or alter a registry record')

    changes = dict(name=name + ' updated', instructions='Read the verified release record.',
                   metadata={'project': 'q4t', 'phase': 'verified'})
    updated = call('update', ident, fields=changes)
    expected = dict(first, **changes)
    require(updated['updated_at'] >= first['updated_at'] and updated == dict(expected, updated_at=updated['updated_at'])
            and call('retrieve', ident) == updated, 'Agent configuration or read-after-update differs')
    require(call('delete', ident) == dict(id=ident, object='agent.deleted', deleted=True),
            'Agent deletion was not acknowledged')
    call('retrieve', ident, missing=True)
    require(call('list')['data'] == [sibling], 'Deleting the Agent changed its sibling')
    require(call('delete', other) == dict(id=other, object='agent.deleted', deleted=True),
            'Sibling deletion was not acknowledged')
    empty = call('list')
    require(empty['data'] == [] and empty['has_more'] is False and len(rows) == 16,
            'Owned Agent registry was not empty after both deletions')
    return dict(sdk=sdk, mode='generic' if sdk in GENERIC else 'resource',
                agent=ident, sibling=other, requests=rows)


def exercise_actor(sdk, runtime, cfg, errors, contract):
    with reader(sdk, runtime, cfg, errors) as send:
        def exchange(command):
            result = send(command)
            return dict(wire=result['wire'], projection=projection(result['parsed']))
        return scenario(sdk, exchange, contract.catalog, contract)


def verify_actor(actor, sdk, catalog, contract=None):
    saved = iter(actor['requests'])

    def replay(_command):
        row = next(saved)
        raw = {k: v for k, v in row.items() if k not in ('schema', 'sdk_projection')}
        return dict(wire=raw, projection=row['sdk_projection'])

    reconstructed = scenario(sdk, replay, catalog, contract)
    require(next(saved, None) is None and reconstructed == actor, 'Extra, modified or misattributed Agent receipt')
    return reconstructed['requests']
