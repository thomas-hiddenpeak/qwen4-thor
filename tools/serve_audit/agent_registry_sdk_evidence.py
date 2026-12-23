"""Attribute Agent resource scenarios to their installed releases and stock SDKs."""
from collections import Counter
import hashlib
import json
import re

from .agent_registry_business import verify_actor
from .agent_resource_business import verify_actor as verify_resources
from .automation_sdk_business import verify_actor as verify_automations
from .producer_sdk_evidence import capture, require
from .render_sdk_matrix import CATALOG, sha


def issued_run(directory, bundle_name, clients):
    receipt = directory / 'issued-six-sdk.json'
    proof = json.loads(receipt.read_bytes())
    bundle = directory.parent / bundle_name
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
    return proof, actors


def finish(directory, name, proof, actors, packets, expected_statuses):
    receipt = directory / 'issued-six-sdk.json'
    wire = directory / 'issued-six-sdk-wire.json'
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
    require(statuses == proof['statuses'] == expected_statuses and
            len({r['trace'] for _, r in packets}) == proof['runtime']['requests'] == sum(expected_statuses.values()) and
            proof['schema_validated_responses'] == len(packets) and
            proof['official_openapi_sha256'] == json.loads(CATALOG.read_bytes())['official_openapi_sha256'],
            'Agent SDK request identity, schema or outcomes differ')
    source = dict(revision=proof['revision'], manifest=proof['manifest'], requests=len(packets),
                  transport='native TLS, issued engine and ingress, two private tenants',
                  wire=str(wire.relative_to(directory.parent)), wire_sha256=sha(wire),
                  receipt=str(receipt.relative_to(directory.parent)), receipt_sha256=sha(receipt))
    return name, packets, statuses, source


def agent_registry_campaign(directory, clients, catalog):
    proof, actors = issued_run(directory, 'serve-client-ticket-continuity-20261130', clients)
    packets = [(client, row) for client in clients for row in verify_actor(actors[client], client, catalog)]
    require(len({actors[c][key] for c in clients for key in ('agent', 'sibling')}) == 12,
            'Agent ID repeated across SDKs')
    return finish(directory, 'agent-registry', proof, actors, packets, {'200': 61, '201': 12, '404': 24})


def check_write_only(actors, clients):
    fingerprints = {token for client in clients for token in actors[client]['write_only_sha256']}
    require(len(fingerprints) == 2 * len(clients), 'Write-only credential fingerprints repeat')
    for actor in actors.values():
        wire = json.dumps(actor['requests'])
        for token in re.findall(r'[a-f0-9]{64}', wire):
            require(hashlib.sha256(token.encode()).hexdigest() not in fingerprints,
                    'A client received a write-only credential')


def agent_resource_campaign(directory, clients, catalog):
    proof, actors = issued_run(directory, 'serve-metadata-filters-20261130', clients)
    require(all(actors[c]['release'] == proof['revision'] for c in clients),
            'Client release metadata differs from the installed bundle')
    require(len({ident for c in clients for ident in actors[c]['ids'].values()}) == 3 * len(clients),
            'Resource identifiers repeat')
    check_write_only(actors, clients)
    packets = [(client, row) for client in clients for row in verify_resources(actors[client], client, catalog)]
    return finish(directory, 'agent-resources', proof, actors, packets, {'200': 139, '201': 18, '404': 30})


def automation_packets(proof, actors, clients, catalog):
    packets = []
    seen = set()
    for client in clients:
        actor = actors[client]
        require(actor['release'] == proof['revision'], 'Automation release differs from the installed bundle')
        packets.extend((client, row) for row in verify_automations(actor, client, catalog))
        identifiers = [actor[k] for k in ('agent', 'periodic', 'once', 'manual_invocation',
                                           'timed_invocation', 'session')] + actor['turns']
        require(len(set(identifiers)) == 8 and seen.isdisjoint(identifiers),
                'Automation, invocation, session or turn identity was reused')
        seen.update(identifiers)
    return packets


def agent_automation_campaign(directory, clients, catalog):
    proof, actors = issued_run(directory, 'serve-vault-create-metadata-20261130', clients)
    packets = automation_packets(proof, actors, clients, catalog)
    # The agent and both schedules are created. Five scoped or deleted reads
    # return 404. Each client can take a different number of successful polls.
    created = 3 * len(clients)
    missing = 5 * len(clients)
    expected = {'200': 1 + len(packets) - created - missing, '201': created, '404': missing}
    return finish(directory, 'agent-automations', proof, actors, packets, expected)
