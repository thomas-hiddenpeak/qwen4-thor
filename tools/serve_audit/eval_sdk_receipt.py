"""Verify Evals business exchanges against their typed scenario and actual request targets."""
from collections import Counter
import json
from pathlib import Path
import re
from urllib.parse import parse_qsl, urlsplit

from .eval_business import scenario
from .producer_sdk_evidence import require
from .render_sdk_matrix import CATALOG, sha


def verify_actor(actor, client, catalog, counts):
    require(actor['sdk'] == client, 'Evals SDK version differs')
    base = urlsplit(actor['base'])
    require(base.scheme == 'https' and base.hostname == '127.0.0.1' and base.port and
            base.path == '/v1' and not any((base.username, base.password, base.query, base.fragment)),
            'Expected native loopback TLS')
    methods = {py.removeprefix('evals.'): (verb, route)
               for verb, route, py, _, _ in json.loads(CATALOG.read_bytes())['rows']
               if py.startswith('evals.')}
    wire = actor['requests']
    require(20 <= len(wire) <= 29, 'Evals request count outside the bounded polling contract')
    rows = iter(wire)
    seen = set()

    def call(op, *args, tenant='owner', missing=False, **params):
        row = next(rows)
        action = 'runs.output_items.list' if op == 'runs.output_items.next_page' else op
        verb, route = methods[action]
        values = dict(params)
        ids = iter(args)
        path = '/v1' + re.sub(r'\{(\w+)\}', lambda m:
            str(values.pop(m[1]) if m[1] in values else next(ids)), route)
        require(next(ids, None) is None, 'Unexpected Evals resource identity')
        if action == 'runs.cancel' and client in catalog.legacy_cancel_clients:
            path = path.removesuffix('/cancel')
        require((row['method'], row['path'], row['mime'], row['tenant']) ==
                (verb, path, 'application/json', tenant), 'Wrong Evals method, resource or tenant')
        query = sorted((k, str(v)) for k, v in values.items()) if verb == 'GET' else []
        require(sorted(parse_qsl(row['query'], strict_parsing=True, keep_blank_values=True)) == query,
                'Evals filters or continuation cursor differ')
        require(catalog.match(row, client=client) == (verb, route), 'Evals canonical operation differs')
        trace = row['trace']
        require(isinstance(trace, str) and re.fullmatch(r'\S+', trace) and trace not in seen,
                'Missing or repeated Evals HTTP request ID')
        seen.add(trace)
        status = 404 if missing else 201 if action in ('create', 'runs.create') else 200
        require(row['status'] == status, 'Evals HTTP status differs')
        body = row['reply']
        if missing:
            require(set(body) == {'error'} and body['error']['code'] == 'object_not_found',
                    'Expected a foreign or deleted Evals object')
            return
        if action == 'runs.create':
            require((body['data_source'], body['name']) == (params['data_source'], params['name']),
                    'Grading inputs differ from the submitted project rows')
        return body

    ids = scenario(call, counts, actor['base'], wait=lambda _: None)
    require(next(rows, None) is None and ids == actor['ids'], 'Evals resource or packet sequence differs')
    return wire


def validate_schema(actors, specification, catalog, counts):
    from .json_response_contract import JsonResponseContract

    require(sha(specification) == json.loads(CATALOG.read_bytes())['official_openapi_sha256'],
            'Evals OpenAPI snapshot differs')
    check = JsonResponseContract(json.loads(specification.read_bytes()), catalog)
    schemas, methods, cancellations = Counter(), set(), {}
    traces = set()
    for client, actor in actors.items():
        for row in verify_actor(actor, client, catalog, counts):
            verb, route, origin = check.check(row, row['reply'], client=client)
            schemas[origin] += 1
            methods.add((verb, route))
            if route.endswith('/cancel'):
                cancellations[client] = row['path']
            require(row['trace'] not in traces, 'Repeated request between Evals clients')
            traces.add(row['trace'])
    require(len(methods) == 12 and len(cancellations) == len(actors), 'Incomplete Evals coverage')
    return dict(official_sha256=sha(specification), schemas=dict(schemas), methods=len(methods),
                requests=len(traces), cancel_paths=cancellations)
