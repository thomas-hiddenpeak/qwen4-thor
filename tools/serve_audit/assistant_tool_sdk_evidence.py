"""Attribute a native Assistants tool-call cycle to each installed SDK and publication."""
from .agent_registry_sdk_evidence import finish, issued_run
from .assistant_tool_business import MAX_REQUESTS, verify_actor
from .producer_sdk_evidence import require


def assistant_packets(proof, actors, clients, catalog):
    identities = set()
    packets = []
    for sdk in clients:
        actor = actors[sdk]
        rows = verify_actor(actor, sdk, catalog)
        owned = [actor['assistant'], *actor['threads'], *actor['runs'], *actor['tool_calls'],
                 actor['step'], actor['message']]
        positives = {(r['method'], r['schema']) for r in rows if 200 <= r['status'] < 300}
        require(actor['release'] == proof['revision'] and actor['answer'] == str(proof['revision'])
                and actor['mode'] == 'resource' and len(set(owned)) == 9
                and not identities.intersection(owned) and len(rows) <= MAX_REQUESTS,
                'Assistants tool result, SDK mode, request count or resource identity differs')
        require(proof['per_sdk'][sdk] == dict(requests=len(rows), answer=actor['answer'],
                    successful_methods=len(positives), completed_run=actor['runs'][0], cancelled_run=actor['runs'][1],
                    completed_call=actor['tool_calls'][0], cancelled_call=actor['tool_calls'][1]),
                'Assistants SDK receipt does not match both runs')
        identities.update(owned)
        packets.extend((sdk, row) for row in rows)
    require(len(identities) == 9 * len(clients), 'Assistants identities repeat')
    return packets


def assistant_tool_campaign(directory, clients, catalog):
    proof, actors = issued_run(directory, 'serve-vault-create-metadata-20261130', clients)
    packets = assistant_packets(proof, actors, clients, catalog)
    # Each SDK observes one invalid output, three inaccessible resources and
    # one submission after completion. Readiness polls contribute only HTTP 200.
    expected = {'400': len(clients), '404': 3 * len(clients), '409': len(clients),
                '200': len(packets) + 1 - 5 * len(clients)}
    return finish(directory, 'assistant-runs', proof, actors, packets, expected)
