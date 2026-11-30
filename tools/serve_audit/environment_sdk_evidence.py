"""Bind official workspace SDK event and file receipts to the published service."""
import json

from .agent_registry_sdk_evidence import finish, issued_run
from .environment_sdk_business import GENERIC, verify_actor
from .producer_sdk_evidence import require
from .vector_file_handoff import source_document


def environment_campaign(directory, clients, catalog):
    proof, actors = issued_run(directory, 'serve-vector-file-filters-20261130', clients)
    document = source_document(directory.parent/'serve-vault-create-metadata-20261130/delivery.json')
    revision = str(json.loads(document)['publication_revision'])
    identities = set()
    packets = []
    for sdk in clients:
        actor = actors[sdk]
        rows = verify_actor(actor, sdk, document, catalog, attached=True)
        owned = set(actor['ids'].values())
        successes = {(r['method'], r['schema']) for r in rows if r['status'] < 300}
        stream, = (r for r in rows if r['mime'] == 'text/event-stream')
        ack, = (r for r in rows if r['status'] == 202)
        require(len(rows) == 27 and len(owned) == 3 and not owned.intersection(identities) and
                actor['mode'] == ('generic' if sdk in GENERIC else 'resource') and actor['answer'] == revision and
                proof['per_sdk'][sdk] == dict(requests=len(rows), ids=actor['ids'], answer=actor['answer'],
                successful_methods=len(successes), acknowledged=ack['trace'], subscribed=stream['trace']),
                'Workspace owners, decoded SDK turn, acknowledgement or subscription differ')
        identities.update(owned)
        packets.extend((sdk, row) for row in rows)
    require(proof['content_checked'] == dict(json_responses=151, empty_accepted=6, event_streams=6) and
            len(identities) == 18, 'Workspace response contract counts or resource identities differ')
    return finish(directory, 'agent-environments', proof, actors, packets,
                  {'200': 91, '201': 24, '202': 6, '404': 30, '409': 12})
