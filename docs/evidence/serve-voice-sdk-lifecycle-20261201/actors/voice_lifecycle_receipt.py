"""Attribute registered consent, custom Speech and independent ASR to each actual SDK call."""
from collections import Counter
import json
from pathlib import Path
from urllib.parse import urlencode

from tools.serve_audit.producer_sdk_evidence import require
from tools.serve_audit.render_sdk_matrix import sha
from tools.serve_audit.voice_lifecycle_business import CLIENTS, DIGEST, scenario


def read(path):
    return json.loads(path.read_bytes())


def replay(rows, clips, summaries):
    remaining = iter(rows)
    traces = set()
    clients = []
    for index, sdk in enumerate(CLIENTS):
        role, peer = ('alpha', 'beta') if index % 2 == 0 else ('beta', 'alpha')

        def take(label, action, owner, fields, clip, status):
            row = next(remaining, None)
            require(row is not None and row['label'] == label and row['sdk'] == sdk
                    and row['trace'] not in traces, 'Missing or duplicate voice SDK request')
            traces.add(row['trace'])
            return row

        clients.append(scenario(sdk, index, role, peer, clips, take))
    require(next(remaining, None) is None and clients == summaries and len(traces) == 80
            and len({c['voice'] for c in clients}) == len({c['consent'] for c in clients}) == 6,
            'Stored voice clients, IDs or wire sequence differ')
    require(Counter(r['status'] for r in rows) == {200: 54, 404: 24, 400: 2},
            'Voice authorization, revocation or independent transcript call missing')
    return clients


def check_clips(clips, cpu, diagnostic):
    names = {'consent': 'aiden-consent.wav', 'sample': 'aiden-sample.wav',
             'different': 'fixture-different.wav', 'negated': 'fixture-negated.wav'}
    require(set(clips) == set(names), 'Missing consent, sample or negative recording')
    for key, filename in names.items():
        clip = clips[key]
        require(clip['file'] == filename and clip['content_type'] == 'audio/wav'
                and type(clip['bytes']) is int and clip['bytes'] > 0
                and DIGEST.fullmatch(clip['sha256']), 'Invalid voice recording identity')
        if key in ('consent', 'sample'):
            require(cpu['archived_recordings'][key] == clip['sha256'],
                    'Recording differs from the checked client input')
        else:
            entries = [entry for path, entry in diagnostic['files'].items()
                       if Path(path).name == filename]
            require(entries == [{'bytes': clip['bytes'], 'sha256': clip['sha256']}],
                    'Negative recording differs from diagnosed fixture')
    require(len({clip['sha256'] for clip in clips.values()}) == 4, 'Voice inputs alias')


def campaign(directory, clients, catalog):
    require(tuple(clients) == CLIENTS, 'Unexpected voice SDK versions')
    delivery_dir = directory.parent / 'serve-web-preview-content-20261201'
    delivery_path = delivery_dir / 'delivery.json'
    packages_path = delivery_dir / 'packages.json'
    delivery = read(delivery_path)
    pub = delivery['publication']
    package = read(packages_path)['roles']['primary']
    path = directory / 'issued.json'
    proof = read(path)
    business = read(directory / 'business.json')
    cpu_path = directory / 'cpu.json'
    cpu = read(cpu_path)
    require(pub['status'] == proof['status'] == business['status'] == 'PASS'
            and pub['desired'] == 'STOPPED' and pub['model_starts'] == 0
            and proof['publication_sha256'] == sha(delivery_path)
            and delivery['evidence_sha256']['packages.json'] == sha(packages_path)
            and proof['revision'] == business['publication'] == pub['publication_revision']
            and proof['manifest'] == business['manifest'] == pub['primary'] == package['manifest']
            and proof['engine'] == pub['engine'] == package['engine'] and proof['ingress'] == package['entry'],
            'Business run does not use the issued stationary deployment and native ingress')
    require(proof['cpu_sha256'] == sha(cpu_path) and cpu['status'] == 'PASS_CPU_SDK_LOOPBACK_TLS'
            and cpu['live_service_requests'] == 0 and cpu['tls_requests'] == 60,
            'Voice client serialization was not checked independently')
    check_clips(proof['clips'], cpu, read(directory.parent / 'serve-voice-identity-diagnostic-20261119/index.json'))
    require(proof['business_sha256'] == sha(directory/'business.json')
            and proof['wire_sha256'] == business['wire_sha256'] == sha(directory/'wire.json')
            and proof['chat'] == business['chat'] == '42',
            'Voice business or captured requests differ')
    names = {'stage.py', 'namespace.sh', 'capture_exchange.py', 'capture_business.py', 'voice_sdk.py',
             'voice_sdk.mjs', 'sdk.mjs', 'voice_lifecycle_business.py', 'voice_lifecycle_receipt.py'}
    require(set(proof['actors']) == names
            and all(sha(directory/'actors'/name) == digest for name, digest in proof['actors'].items())
            and all(proof['actors'][Path(source).name] == digest for source, digest in cpu['sources'].items()),
            'Voice actor hashes or pinned SDK clients differ from the targeted check')
    require(proof['lease_status'] == 'COMPLETED' and proof['nvml_samples'] > 0
            and all(proof[key] is True for key in ('sampler_reaped','zero_owned_processes','ports_released'))
            and proof['model_starts'] == proof['ingress_starts'] == proof['chats'] == 1
            and proof['model_exit'] == 0 and proof['unchanged_files'] == 20 and proof['external_route'] is False
            and DIGEST.fullmatch(proof['nvml_sha256']) and DIGEST.fullmatch(proof['lease_sha256']),
            'Voice execution, tenant isolation or device cleanup incomplete')
    rows = read(directory / 'wire.json')
    replay(rows, proof['clips'], business['clients'])
    require(len(rows) == proof['captured_wires'] == proof['sdk_requests'] == business['sdk_requests']
            and proof['actual_sdk_errors'] == 26 and proof['positive_wires'] == 54, 'Voice request totals differ')
    packets = [(r['sdk'], dict(method=r['method'], path=r['path'], status=r['status'],
                               trace=r['trace'], query=urlencode(r['query']))) for r in rows]
    methods = {(client, catalog.match(wire, client=client)) for client, wire in packets if wire['status'] == 200}
    require(len(methods) == 54 and len({method for _, method in methods}) == 9
            and all(method is not None for _, method in methods), 'Missing successful audio SDK method')
    source = dict(revision=proof['revision'], manifest=proof['manifest'], requests=len(rows),
                  transport='Six pinned SDKs on native TLS; authorized custom Speech retranscribed and revoked',
                  receipt=str(path.relative_to(directory.parent)), receipt_sha256=sha(path), wire_sha256=proof['wire_sha256'])
    return 'issued-custom-voices', packets, dict(Counter(str(r['status']) for r in rows)), source
