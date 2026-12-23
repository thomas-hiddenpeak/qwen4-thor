"""Attribute retained project reviews and live classifications to the registered service."""
from collections import Counter
import json

from .agent_registry_sdk_evidence import finish
from .producer_sdk_evidence import capture, require
from .project_review_business import (ALERT, CASE, DECISIONS, MODERATIONS, RESPONSE,
                                      original_records, verify_actor)
from .render_sdk_matrix import sha


def project_review_campaign(directory, clients, catalog):
    proof = json.loads((directory / 'issued-six-sdk.json').read_bytes())
    release_dir = directory.parent / 'serve-hosted-skill-archives-20261130'
    release = capture(release_dir / 'delivery.json', proof['release_sha256'])
    publication = release['publication']
    capacity = capture(release_dir / 'capacity.json', release['evidence_sha256']['capacity.json'])
    require((proof['revision'], proof['manifest'], proof['engine'], proof['ingress']) ==
            (publication['publication_revision'], publication['primary'], publication['engine'], capacity['ingress']),
            'Reviewed model, native gateway or registration differs')
    cpu = capture(directory / 'cpu.json', proof['cpu_sha256'])
    negotiated = capture(directory / 'client-contract.json', proof['client_contract_sha256'])
    origin = capture(directory.parent / 'serve-project-safety-20261125/records.json', proof['producer_sha256'])
    original = capture(directory / 'producer-wire.json', origin['receipts']['safety-business-01/create/sdk-observations.json'])
    require(cpu['recorded_sdk_calls'] == 30 and cpu['model_starts'] == 0 and negotiated['status'] == 'PASS',
            'Historical playback or negotiated response checks differ')
    records = original_records(origin, original)
    first = directory / 'first-device-requests.jsonl'
    require(sha(first) == negotiated['original_run']['observations_sha256'], 'First device prefix differs')
    prefix = [json.loads(line) for line in first.read_bytes().splitlines()]
    actors = capture(directory / 'issued-six-sdk-wire.json', proof['wire_sha256'])
    require(set(actors) == set(clients) | {'independent-chat'}, 'Review client set differs')
    packets, moderation_ids = [], set()
    for sdk in clients:
        actor = actors[sdk]
        rows = verify_actor(actor, sdk, records, publication, catalog)
        reads = {r['schema'] for r in rows if r['role'] == 'peer' and r['status'] == 404}
        success = {r['schema'] for r in rows if r['status'] == 200}
        require(actor['source_response_sha256'] == negotiated['original_response_sha256']
                and reads == {ALERT, CASE, RESPONSE} and success == reads | {DECISIONS, MODERATIONS}
                and len(rows) == 12 and proof['accessors'][sdk] == dict(Counter(r['accessor'] for r in rows)),
                'Canonical historical response, isolation or classification differs')
        moderation_ids.update(r['reply']['id'] for r in rows if r['schema'] == MODERATIONS and r['status'] == 200)
        packets.extend((sdk, r) for r in rows)
    require(len(moderation_ids) == len(clients), 'A moderation response ID was reused by multiple SDKs')
    for packet, row in zip(prefix, actors['python-2.8.1']['requests'][:3], strict=True):
        require(packet == dict(wire={k: v for k, v in row.items() if k not in ('schema', 'accessor', 'sdk_projection')},
                               accessor=row['accessor'], sdk_projection=row['sdk_projection']),
                'A retained wire, accessor or SDK projection differs from the first device run')
    runtime = proof['runtime']
    require(runtime['status'] == 'PASS' and runtime['starts'] == len(proof['attempts'])
            and runtime['requests'] == 73 and runtime['ports_free'] and runtime['unchanged_default']
            and proof['protected_files'] == 20 and proof['retained_source_files'] == len(cpu['retained_objects']) == 7,
            'Project review device execution or teardown incomplete')
    all_traces = [r['trace'] for _, r in packets] + [actors['independent-chat']['requests'][0]['trace']]
    measured = []
    for attempt in proof['attempts']:
        result, lease = attempt['runtime'], attempt['lease']
        require(result['starts'] == 1 and result['model_exit'] == 0 and result['ports_free']
                and result['unchanged_default'] and lease['backend'] == 'nvml' and lease['inherited']
                and lease['samples'] > 0 and result['recorded_requests'] == len(attempt['request_ids']),
                'Device run, request count or NVML lease differs')
        measured.extend(attempt['request_ids'])
    first_run, completed = proof['attempts']
    require(first_run['request_ids'] == [p['wire']['trace'] for p in prefix] and
            first_run['model_steps'] == 0 and completed['model_steps'] == runtime['model_steps'] == 13 and
            first_run['protected_before_sha256'] == completed['protected_before_sha256'] and
            first_run['runtime'] == negotiated['original_run']['runtime']
            and (first_run['lease']['status'], first_run['lease']['child_returncode']) == ('COMMAND_FAILED', 1)
            and completed['runtime']['status'] == 'PASS' and
            (completed['lease']['status'], completed['lease']['child_returncode']) == ('COMPLETED', 0)
            and len(measured) == len(set(measured)) == 73 and set(measured) == set(all_traces),
            'Requests cannot be attributed to both original device runs')
    return finish(directory, 'project-review', proof, actors, packets, {'200': 31, '400': 18, '404': 24})
