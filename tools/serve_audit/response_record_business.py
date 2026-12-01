"""Read an issued project record across stable and beta Responses clients."""
from urllib.parse import parse_qsl, urlencode
import json
import re

from .agent_registry_business import GENERIC, MODEL, projection
from .producer_sdk_evidence import require
from .project_review_business import answer_text, parsed_digest, sdk_projection


def case(reader, writer, publication, exchange, catalog, *, owner):
    beta = reader in GENERIC
    peer = 'peer' if owner == 'owner' else 'owner'
    require(publication['status'] == 'PASS' and publication['desired'] == 'STOPPED',
            'Expected the issued, stopped project release')
    revision = publication['publication_revision']
    source = json.dumps(publication, ensure_ascii=False, sort_keys=True)
    prompt = [('developer', 'Return only the integer requested from the project release record.'),
              ('user', 'What is the publication_revision in this release record?\n' + source)]
    inputs = [dict(type='message', role=role, content=[dict(type='input_text', text=text)])
              for role, text in prompt]
    count_body = dict(model=MODEL, input=inputs)
    create_body = dict(count_body, store=True, temperature=0, max_output_tokens=48,
                       reasoning={'effort': 'none'}, metadata={'reader': reader, 'writer': writer})
    rows = []
    saved = '/responses/{response_id}'

    def call(sdk, method, route, fields=None, *, ident=None, body=None, selected=False,
             extra=(), role=owner, status=200):
        base = ['beta', 'responses'] if selected else ['responses']
        target = route.replace('{response_id}', ident or '')
        pairs = list(extra) + ([('beta', 'true')] if selected else [])
        path = target + ('?' + urlencode(pairs) if pairs else '')
        if route.endswith('/input_tokens'):
            base.append('input_tokens' if sdk.startswith('python-') else 'inputTokens')
            operation = 'count'
        elif route.endswith('/input_items'):
            base.append('input_items' if sdk.startswith('python-') else 'inputItems')
            operation = 'list'
        else:
            operation = {'POST': 'create', 'GET': 'retrieve', 'DELETE': 'delete'}[method]
        command = dict(verb=method, op=operation, path=path, ident=ident, fields=fields or {},
                       role=role, resource_path=base, expected_error=status if status >= 400 else None)
        packet = exchange(sdk, command)
        raw = packet['wire']
        selector = route + ('?beta=true' if selected else '')
        accessor = 'generic' if selected and sdk in GENERIC else 'resource'
        language, version = sdk.split('-', 1)
        require(packet['accessor'] == accessor and raw['lang'] == ('js' if language == 'node' else 'python')
                and raw['version'] == version and catalog.match(raw, client=sdk) == (method, selector),
                'Installed SDK, accessor or registered method differs')
        require((raw['method'], raw['path'], raw['body'], raw['role'], raw['status'], raw['beta'], raw['mime']) ==
                (method, '/v1' + target, body, role, status, None, 'application/json') and
                sorted(parse_qsl(raw['query'], strict_parsing=True)) == sorted(pairs)
                and re.fullmatch('req-[0-9a-f]{32}', raw['trace']), 'Response wire exchange differs')
        value = raw['reply']
        # A typed Python DELETE intentionally discards the acknowledgement body.
        view = None if status >= 400 or (operation == 'delete' and accessor == 'resource'
                                         and language == 'python') else value
        require(packet['sdk_projection'] == projection(sdk_projection(view)), 'Parsed SDK result differs')
        if status == 404:
            require(value['error']['code'] and ident not in json.dumps(value), 'Object identity exposed')
        rows.append(dict(sdk=sdk, accessor=accessor, sdk_projection=packet['sdk_projection'], wire=raw))
        return value

    count_beta = reader not in ('python-3.55.1', 'node-7.47.0')
    counted = call(reader, 'POST', '/responses/input_tokens', count_body, body=count_body, selected=count_beta)
    require(type(counted['input_tokens']) is int and counted['input_tokens'] > 0, 'Invalid input token count')
    created = call(writer, 'POST', '/responses', create_body, body=create_body)
    ident = created['id']
    require(re.fullmatch('resp_[a-f0-9]{32}', ident) and created['status'] == 'completed' and
            created['metadata'] == create_body['metadata'] and answer_text(created).strip() == str(revision),
            'Stored model response does not answer the project question')
    fetched = call(reader, 'GET', saved, ident=ident, selected=beta)
    require(all(fetched[k] == created[k] for k in ('id', 'created_at', 'model', 'metadata', 'output',
                                                    'usage', 'status', 'store')) and created['store'] is True,
            'The second SDK did not retrieve the stored answer')
    query = [('limit', '2'), ('order', 'asc')]
    page = call(reader, 'GET', saved + '/input_items', dict(limit=2, order='asc'),
                ident=ident, selected=beta, extra=query)
    items = page['data']
    require(len(items) == 2 and page['has_more'] is False and items[0]['id'] != items[1]['id']
            and page['first_id'] == items[0]['id'] and page['last_id'] == items[1]['id']
            and all((item['type'], item['role'], item['content']) == (submitted['type'], submitted['role'],
                    submitted['content']) for item, submitted in zip(items, inputs, strict=True)),
            'Stored project input or item order differs')
    denied = call(reader, 'DELETE', saved, ident=ident, selected=beta, role=peer, status=404)
    deleted = call(reader, 'DELETE', saved, ident=ident, selected=beta)
    require(deleted == dict(id=ident, object='response.deleted', deleted=True), 'Incorrect deletion receipt')
    gone = call(reader, 'GET', saved, ident=ident, selected=beta, status=404)
    require(gone['error']['code'] == denied['error']['code'], 'Erased object still distinguishable to peer')
    require(len({row['wire']['trace'] for row in rows}) == len(rows), 'Repeated exchange')
    return dict(id=ident, reader=reader, writer=writer, owner=owner, counted=counted['input_tokens'], rows=rows)


def observe(send, command):
    packet = send(command)
    parsed = packet['parsed']
    if command['op'] == 'list' and isinstance(parsed, dict) and 'body' in parsed:
        page = parsed['body']
        require(parsed['data'] == page['data'] and parsed['has_more'] == page['has_more'],
                'SDK page properties differ from its response body')
        packet = dict(packet, parsed=page)
    base = ['responses'] if command['op'] in ('create', 'retrieve') else command['resource_path']
    return dict(wire=packet['wire'], accessor=packet['accessor'], sdk_projection=parsed_digest(packet, base))
