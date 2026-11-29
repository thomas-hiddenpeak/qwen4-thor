"""Replay recorded Skills responses against the OpenAPI snapshot used for qualification."""
import argparse
from collections import Counter
import json
from pathlib import Path

from .json_response_contract import JsonResponseContract
from .producer_sdk_evidence import require
from .render_sdk_matrix import CATALOG, sha
from .sdk_business_evidence import CLIENTS, Catalog
from .skills_receipt import verify
from .skills_sdk_evidence import archive_inputs


def check(directory, specification, wire, *, issued):
    source = directory.parent / 'serve-environment-file-pages-20261129'
    catalogue = json.loads(CATALOG.read_bytes())
    expected = catalogue['official_openapi_sha256']
    require(sha(specification) == expected, 'OpenAPI snapshot differs from qualification')
    archives = archive_inputs(directory, json.loads((source / 'delivery.json').read_bytes())['publication'])
    captures = json.loads(wire.read_bytes())
    if issued:
        require(isinstance(captures, dict) and set(captures) == set(CLIENTS) | {'independent-chat'},
                'Expected signed device actors and independent Chat')
    else:
        require(isinstance(captures, list) and len(captures) == len(CLIENTS)
                and {r['sdk'] for r in captures} == set(CLIENTS), 'Expected the CPU Skills actors')
        captures = {r['sdk']: r for r in captures}

    spec = json.loads(specification.read_bytes())
    catalog = Catalog(catalogue['rows'])
    validator = JsonResponseContract(spec, catalog)
    counts, operations = Counter(), Counter()
    seen = set()
    for sdk, actor in captures.items():
        if sdk == 'independent-chat':
            rows = actor['requests']
            require(len(rows) == 1 and actor['sdk'] == 'python-3.55.1'
                    and (rows[0]['method'], rows[0]['path']) == ('POST', '/v1/chat/completions'),
                    'Unexpected companion Chat')
        else:
            rows = verify(sdk, actor, archives)
        for row in rows:
            method, route = catalog.match(row)
            if row['mime'] == 'application/zip':
                response = spec['paths'][route][method.lower()]['responses'][str(row['status'])]
                require(response.get('content', {}).get('application/zip', {}).get('schema')
                        == {'type': 'string', 'format': 'binary'},
                        'Expected an operation that declares a binary ZIP')
                kind = 'operation_zip'
            else:
                actual_method, actual_route, kind = validator.check(row, row['reply'])
                require((actual_method, actual_route, kind) == (method, route, 'operation'),
                        'Missing declared JSON success or error response')
            require(row['trace'] not in seen, 'Duplicate Skills HTTP response')
            seen.add(row['trace'])
            counts[kind] += 1
            operations[method + ' ' + route] += 1
    require(counts == {'operation_zip': 12, 'operation': 84 + int(issued)}
            and len(operations) == 11 + int(issued), 'Incomplete Skills schema coverage')
    return dict(phase='device' if issued else 'cpu', official_sha256=expected, catalog_sha256=sha(CATALOG),
                counts=dict(counts), operations=dict(sorted(operations.items())), distinct_requests=len(seen),
                wire_sha256=sha(wire))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('specification', type=Path)
    parser.add_argument('wire', type=Path)
    parser.add_argument('--issued', action='store_true', help='Verify the issued-service capture including Chat')
    args = parser.parse_args()
    print(json.dumps(check(args.wire.parent, args.specification, args.wire, issued=args.issued), indent=2))
