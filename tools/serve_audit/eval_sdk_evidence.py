"""Attribute Evals business, including legacy cancel URLs, to issued SDK exchanges."""
from collections import Counter
import json

from .eval_sdk_receipt import verify_actor
from .producer_sdk_evidence import capture, require
from .render_sdk_matrix import sha


def eval_campaign(directory, clients, catalog):
    path = directory / 'issued-six-sdk.json'
    proof = json.loads(path.read_bytes())
    issued = directory.parent / 'serve-vector-store-expiration-20261129/delivery.json'
    release = capture(issued, proof['issued_release_sha256'])['publication']
    require(proof['status'] == release['status'] == 'PASS' and release['desired'] == 'STOPPED'
            and (release['publication_revision'], release['engine'], release['primary']) ==
                (proof['revision'], proof['engine'], proof['manifest']), 'Issued Evals release differs')
    run, lease = proof['runtime'], proof['lease']
    require(run['status'] == 'PASS' and run['ports_free'] and run['unchanged_default']
            and run['model_exit'] == 0 and run['starts'] == 1 and proof['protected_files'] == 20
            and lease['status'] == 'COMPLETED' and lease['backend'] == 'nvml' and lease['inherited']
            and lease['child_returncode'] == 0 and lease['samples'] > 0, 'Incomplete Evals device qualification')
    scope = directory.parent / 'serve-scope-decision-20261120/decision.json'
    counts = capture(scope, proof['scope_sha256'])['counts']
    wire = directory / 'issued-six-sdk-wire.json'
    records = capture(wire, proof['wire_sha256'])
    require(set(records) == set(clients) | {'independent-chat'}, 'Missing or additional Evals SDK')
    packets = [(sdk, r) for sdk in clients for r in verify_actor(records[sdk], sdk, catalog, counts)]
    require(len({records[sdk]['ids']['evaluation'] for sdk in clients}) == len(clients),
            'Evals client reused an earlier definition')
    schema = proof['schema']
    require(schema['methods'] == 12 and schema['schemas'] == {'operation': len(packets)}
            and schema['requests'] == len(packets) and set(schema['cancel_paths']) == set(clients),
            'Incomplete Evals response contract evidence')
    for sdk in clients:
        row, = (r for r in records[sdk]['requests']
                if catalog.match(r, client=sdk)[1].endswith('/cancel'))
        require(row['path'] == schema['cancel_paths'][sdk], 'Evals cancel URL differs from schema replay')
    chat = records['independent-chat']
    require(chat['sdk'] == 'python-3.55.1' and chat['mode'] == 'resource' and len(chat['requests']) == 1,
            'Missing independent stock SDK Chat')
    row = chat['requests'][0]
    choice = row['reply']['choices'][0]
    require((row['method'], row['path'], row['query'], row['mime'], row['status']) ==
            ('POST', '/v1/chat/completions', '', 'application/json', 200)
            and choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == '42'
            and row['reply']['usage']['completion_tokens'] > 0, 'Independent Evals Chat differs')
    packets.append((chat['sdk'], row))
    statuses = Counter(str(r['status']) for _, r in packets)
    require(len(packets) == run['requests'] == len({r['trace'] for _, r in packets})
            and statuses == proof['statuses'] and statuses['404'] == 24 and statuses['201'] == 18,
            'Evals trace uniqueness or HTTP outcomes differ')
    source = dict(revision=proof['revision'], manifest=proof['manifest'],
                  transport='native TLS, issued engine and ingress, two private tenants',
                  requests=len(packets), wire=str(wire.relative_to(directory.parent)), wire_sha256=sha(wire),
                  receipt=str(path.relative_to(directory.parent)), receipt_sha256=sha(path))
    return 'evals', packets, statuses, source
