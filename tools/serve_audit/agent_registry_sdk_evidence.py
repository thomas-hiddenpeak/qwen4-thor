"""Attribute the Agent registry scenarios to their installed release and stock SDKs."""
from collections import Counter
import json

from .agent_registry_business import verify_actor
from .producer_sdk_evidence import capture, require
from .render_sdk_matrix import CATALOG, sha


def agent_registry_campaign(directory, clients, catalog):
    receipt = directory / 'issued-six-sdk.json'
    proof = json.loads(receipt.read_bytes())
    bundle = directory.parent / 'serve-client-ticket-continuity-20261130'
    delivery = capture(bundle / 'delivery.json', proof['release_sha256'])
    release = delivery['publication']
    capacity = capture(bundle / 'capacity.json', delivery['evidence_sha256']['capacity.json'])
    require(release['desired'] == 'STOPPED' and release['status'] == 'PASS'
            and (proof['revision'], proof['manifest'], proof['engine'], proof['ingress']) ==
            (release['publication_revision'], release['primary'], release['engine'], capacity['ingress']),
            'Agent qualification release differs')
    run, lease = proof['runtime'], proof['lease']
    require(run['status'] == 'PASS' and run['starts'] == 1 and run['model_exit'] == 0
            and run['ports_free'] and run['unchanged_default'] and proof['protected_files'] == 20
            and (lease['status'], lease['backend'], lease['inherited'], lease['child_returncode']) ==
            ('COMPLETED', 'nvml', True, 0) and lease['samples'] > 0, 'Agent device qualification incomplete')
    wire = directory / 'issued-six-sdk-wire.json'
    actors = capture(wire, proof['wire_sha256'])
    require(set(actors) == set(clients) | {'independent-chat'}, 'Agent SDK set differs')
    packets = [(client, row) for client in clients for row in verify_actor(actors[client], client, catalog)]
    require(len({actors[c][key] for c in clients for key in ('agent', 'sibling')}) == 12,
            'Agent ID repeated across SDKs')
    control = actors['independent-chat']
    row, = control['requests']
    choice, = row['reply']['choices']
    require(control['sdk'] == 'python-3.55.1' and control['mode'] == 'resource' and
            (row['method'], row['path'], row['query'], row['status'], row['mime']) ==
            ('POST', '/v1/chat/completions', '', 200, 'application/json') and
            choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == '42'
            and row['reply']['usage']['completion_tokens'] > 0, 'Independent Agent control Chat differs')
    packets.append((control['sdk'], row))
    statuses = Counter(str(r['status']) for _, r in packets)
    require(statuses == proof['statuses'] == {'200': 61, '201': 12, '404': 24} and
            len({r['trace'] for _, r in packets}) == run['requests'] == 97 and
            proof['schema_validated_responses'] == len(packets) and
            proof['official_openapi_sha256'] == json.loads(CATALOG.read_bytes())['official_openapi_sha256'],
            'Agent SDK request identity, schema or outcomes differ')
    source = dict(revision=proof['revision'], manifest=proof['manifest'], requests=len(packets),
                  transport='native TLS, issued engine and ingress, two private tenants',
                  wire=str(wire.relative_to(directory.parent)), wire_sha256=sha(wire),
                  receipt=str(receipt.relative_to(directory.parent)), receipt_sha256=sha(receipt))
    return 'agent-registry', packets, statuses, source
