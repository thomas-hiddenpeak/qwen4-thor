"""Attribute stored project queries and their deletion to the SDK and selector on the wire."""
from collections import Counter
import json

from .producer_sdk_evidence import require
from .render_sdk_matrix import sha
from .response_record_business import case


def response_rows(rows, business, publication, clients, catalog):
    """Reconstruct both customers' operations from the release used for the actual run."""
    stream = iter(rows)
    packets = []
    records = []
    traces = set()
    def replay(sdk, _command):
        row = next(stream, None)
        require(row is not None and row['sdk'] == sdk and row['wire']['trace'] not in traces,
                'Missing, repeated or misattributed SDK request')
        traces.add(row['wire']['trace'])
        packets.append((sdk, row['wire']))
        return row
    for i, sdk in enumerate(clients):
        record = case(sdk, clients[(i + 1) % len(clients)], publication, replay, catalog,
                      owner='peer' if i % 2 else 'owner')
        records.append({k:v for k,v in record.items() if k != 'rows'})
    require(next(stream, None) is None and records == business['records'] and
            len({r['id'] for r in records}) == 6 and len({r['counted'] for r in records}) == 1,
            'Unexpected or incomplete stored response handoff')
    return packets


def campaign(directory, clients, catalog):
    receipt = directory / 'issued.json'
    wire = directory / 'wire.json'
    release_dir = directory.parent / 'serve-live-media-discovery-20261201'
    release = release_dir / 'delivery.json'
    delivery = json.loads(release.read_bytes())
    publication = delivery['publication']
    proof = json.loads(receipt.read_bytes())
    business = json.loads((directory/'business.json').read_bytes())
    packaged = release_dir/'packages.json'
    require(proof['status'] == business['status'] == publication['status'] == 'PASS' and
            publication['desired'] == 'STOPPED' and
            (proof['revision'], proof['manifest'], proof['engine']) ==
            (publication['publication_revision'], publication['primary'], publication['engine']) and
            proof['ingress'] == json.loads(packaged.read_bytes())['packages']['primary']['native_gateway'] and
            sha(packaged) == delivery['evidence_sha256']['packages.json'] and
            proof['source_sha256'] == business['source_sha256'] == sha(release) and business['chat'] == '42' and
            proof['business_sha256'] == sha(directory/'business.json') and
            proof['wire_sha256'] == business['wire_sha256'] == sha(wire), 'Issued response records differ')
    prior = directory.parent/'serve-realtime-call-controls-sdk-20261201/actors/issued_calls.py'
    names = {'stage.py','namespace.sh','response_record_business.py','agent_registry_business.py',
             'agent_registry_reader.py','agent_registry_reader.mjs'}
    require(set(proof['actors']) == names and all(sha(directory/'actors'/n) == h
            for n,h in proof['actors'].items()) and proof['base_harness_sha256'] == sha(prior),
            'SDK observer or bounded stage changed')
    require(proof['strict_lease'] == 'COMPLETED' and proof['monitor_samples'] > 0 and
            all(proof[k] is True for k in ('model_context_observed','worker_reaped','lease_held_through_cleanup',
                                           'ports_released','deployment_unchanged'))
            and proof['external_route'] is False and proof['remaining'] == [] and proof['model_exit'] == 0
            and proof['model_starts'] == proof['ingress_starts'] == proof['chats'] == 1
            and proof['sdk_requests'] == 42 and proof['protected_deployment_files'] == 20,
            'Response SDK device run or cleanup incomplete')
    packets = response_rows(json.loads(wire.read_bytes()), business, publication, clients, catalog)
    statuses = dict(Counter(str(row['status']) for _,row in packets))
    require(statuses == {'200': 30, '404': 12}, 'Incomplete responses or isolation controls')
    source = dict(revision=proof['revision'], manifest=proof['manifest'], requests=len(packets),
                  transport='Authenticated native HTTPS for shared project Responses and input records',
                  receipt=str(receipt.relative_to(directory.parent)), receipt_sha256=sha(receipt),
                  wire_sha256=sha(wire))
    return 'issued-response-records', packets, statuses, source
