"""Attribute only stock SDK requests from the issued ChatKit browser scenario."""
from collections import Counter
import json

from .chatkit_sdk_receipt import verify_actor
from .producer_sdk_evidence import capture, require
from .render_sdk_matrix import sha


def chatkit_campaign(directory, clients, catalog):
    receipt = directory / 'issued-six-sdk.json'
    proof = json.loads(receipt.read_bytes())
    release = capture(directory.parent/proof['release'], proof['release_sha256'])['publication']
    revision = proof['revision']
    require(release['status'] == 'PASS' and release['desired'] == 'STOPPED' and
            (revision, proof['manifest'], proof['engine']) ==
            (release['publication_revision'], release['primary'], release['engine']), 'Unexpected ChatKit release')
    run, lease = proof['runtime'], proof['lease']
    require(run['status'] == 'PASS' and run['starts'] == 1 and run['model_exit'] == 0 and
            run['ports_free'] and run['unchanged_default'] and proof['protected_files'] == 20 and
            (lease['status'], lease['backend'], lease['inherited'], lease['child_returncode']) ==
            ('COMPLETED', 'nvml', True, 0) and lease['samples'] > 0, 'Incomplete ChatKit GPU qualification')
    wire = directory / 'issued-six-sdk-wire.json'
    rows = capture(wire, proof['wire_sha256'])
    require(set(rows) == set(clients) | {'workflow', 'independent-chat'}, 'Unexpected ChatKit participants')
    packets = [(sdk, r) for sdk in clients for r in verify_actor(rows[sdk], sdk, revision, catalog)]
    for field in ('thread', 'session', 'call_id', 'answer_id'):
        require(len({rows[sdk][field] for sdk in clients}) == len(clients), 'ChatKit reused ' + field)
    setup = rows['workflow']
    require((setup['method'], setup['path'], setup['status']) == ('POST', '/v1/agents', 201) and
            all(rows[c]['requests'][0]['reply']['workflow']['id'] == setup['agent'] for c in clients),
            'ChatKit session workflow differs from the deployed agent')
    browser = [r for c in clients for r in rows[c]['browser']]
    control = rows['independent-chat']
    row, = control['requests']
    choice, = row['reply']['choices']
    require(control['sdk'] == 'python-3.55.1' and control['mode'] == 'resource' and
            (row['method'], row['path'], row['query'], row['mime'], row['status']) ==
            ('POST', '/v1/chat/completions', '', 'application/json', 200) and
            choice['message']['content'].strip() == '42' and choice['finish_reason'] == 'stop' and
            row['reply']['usage']['completion_tokens'] > 0, 'Independent ChatKit model control failed')
    packets.append((control['sdk'], row))
    statuses = Counter(str(r['status']) for _, r in packets)
    traces = [r['trace'] for _, r in packets] + [r['trace'] for r in browser] + [setup['trace']]
    require(len(packets) == 61 and statuses == proof['sdk_statuses'] == {'200': 43, '404': 18} and
            len(browser) == 24 and len(traces) == len(set(traces)) == run['requests'] == 86,
            'ChatKit request attribution or trace uniqueness differs')
    require(proof['schema_validation'] == {'live_sdk_replies': 61, 'secret_bearing': 12,
            'unchanged_replayed': 49, 'validated_before_secret_redaction': True},
            'Missing ChatKit live contract validation')
    source = dict(revision=revision, manifest=proof['manifest'], requests=len(packets),
                  transport='native TLS, issued engine and ingress, two private tenants',
                  wire=str(wire.relative_to(directory.parent)), wire_sha256=sha(wire),
                  receipt=str(receipt.relative_to(directory.parent)), receipt_sha256=sha(receipt))
    return 'chatkit', packets, statuses, source
