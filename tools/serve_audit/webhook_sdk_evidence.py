"""Index issued Webhook lifecycles using their actual tenant, SDK and signed deliveries."""
from collections import Counter
import json

from .producer_sdk_evidence import capture, require
from .render_sdk_matrix import CATALOG, sha
from .webhook_receipt import verify


def webhook_campaign(directory, clients):
    path = directory/'issued-six-sdk.json'
    proof = json.loads(path.read_bytes())
    release_path = directory.parent/'serve-resource-observer-replies-20261129/delivery.json'
    release = capture(release_path,proof['issued_release_sha256'])['publication']
    require(release['status'] == 'PASS' and release['desired'] == 'STOPPED'
            and release['publication_revision'] == proof['revision'] and release['engine'] == proof['engine']
            and release['primary'] == proof['manifest'], 'Webhook qualification release differs')
    lease, run = proof['lease'], proof['runtime']
    require(lease['status'] == 'COMPLETED' and lease['backend'] == 'nvml' and lease['samples'] > 0
            and lease['inherited'] and lease['child_returncode'] == 0 and run['status'] == 'PASS'
            and run['starts'] == 1 and run['model_exit'] == 0 and run['ports_free'] and run['unchanged_default']
            and proof['protected_files'] == 20, 'Incomplete Webhook device qualification')
    policy = proof['subscriber_policy']
    require(policy['public_networks'] is False and policy['allow_http'] is False and policy['max_redirects'] == 0
            and policy['allowed_hosts'] == ['127.0.0.1'] and policy['allowed_networks'] == ['127.0.0.1/32']
            and len(policy['ports']) == 1 and policy['timeout_ms'] == 3500, 'Unexpected subscriber scope')
    history = directory.parent/'serve-sdk-method-matrix-20261127/foreground.json'
    events = capture(history,proof['historical_catalogue_sha256'])['tls_event_catalog']['sdk_results'][0]['data']
    require(len(events) == len(set(events)) == 23, 'Historical Webhook event catalogue differs')
    wire = directory/'issued-six-sdk-wire.json'
    actors = capture(wire,proof['wire_sha256'])
    require(set(actors) == set(clients) | {'independent-chat'}, 'Unexpected Webhook actors')
    packets = [(sdk,r) for sdk in clients for r in verify(actors[sdk],sdk,events)]
    require(len({r['trace'] for _,r in packets}) == len(packets) == 120
            and len({actors[sdk][k] for k in ('endpoint','other') for sdk in clients}) == 12
            and len({r['signing_secret_sha256'] for _,r in packets if 'signing_secret_sha256' in r}) == 24
            and len({d['event'] for sdk in clients for d in actors[sdk]['deliveries']}) == 18,
            'Webhook event, key, endpoint or request identity reused')
    require(all(actors[sdk]['subscriber'] == f"https://127.0.0.1:{policy['ports'][0]}/events/{sdk}"
                for sdk in clients), 'Webhook actor used a different subscriber')
    require(proof['official_openapi_sha256'] == json.loads(CATALOG.read_bytes())['official_openapi_sha256']
            and proof['live_operation_replies'] == len(packets) + 1,
            'Missing original Webhook response validation')
    chat = actors['independent-chat']
    require(chat['sdk'] == 'python-3.55.1' and chat['mode'] == 'resource' and len(chat['requests']) == 1,
            'Unexpected Webhook companion Chat')
    row = chat['requests'][0]
    choice = row['reply']['choices'][0]
    require((row['method'],row['path'],row['query'],row['status'],row['mime']) ==
            ('POST','/v1/chat/completions','',200,'application/json') and choice['finish_reason'] == 'stop'
            and choice['message']['content'].strip() == '42' and row['reply']['usage']['completion_tokens'] > 0,
            'Companion Webhook Chat differs')
    packets.append((chat['sdk'],row))
    statuses = Counter(str(r['status']) for _,r in packets)
    require(len({r['trace'] for _,r in packets}) == run['requests'] == 121
            and statuses == proof['statuses'] == {'200':97,'404':24}, 'Webhook HTTP outcomes differ')
    source = dict(revision=proof['revision'],manifest=proof['manifest'],transport='issued engine, native TLS, private HTTPS subscriber',
                  requests=len(packets),signed_deliveries=18,receipt=str(path.relative_to(directory.parent)),
                  receipt_sha256=sha(path),wire=str(wire.relative_to(directory.parent)),wire_sha256=sha(wire))
    return 'webhooks',packets,statuses,source
