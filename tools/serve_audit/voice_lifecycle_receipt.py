"""Attribute published voice SDK coverage to the two measured rev644 light runs."""
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
from urllib.parse import urlencode

from .producer_sdk_evidence import require
from .render_sdk_matrix import sha
from .voice_lifecycle_business import CLIENTS, DIGEST, scenario


def read(path):
    return json.loads(path.read_bytes())


def check_clips(clips, cpu, diagnostic):
    expected = {'consent': 'aiden-consent.wav', 'sample': 'aiden-sample.wav',
                'negated': 'fixture-negated.wav', 'different': 'fixture-different.wav'}
    require(clips.keys() == expected.keys(), 'Missing voice recording')
    for key, filename in expected.items():
        clip = clips[key]
        require(clip['file'] == filename and clip['content_type'] == 'audio/wav'
                and type(clip['bytes']) is int and clip['bytes'] > 0
                and DIGEST.fullmatch(clip['sha256']), 'Invalid voice recording identity')
        if key in ('consent', 'sample'):
            require(cpu['archived_recordings'][key] == clip['sha256'],
                    'Voice input differs from the CPU-verified recording')
        else:
            matching = [entry for path, entry in diagnostic['files'].items()
                        if Path(path).name == filename]
            require(matching == [{'bytes': clip['bytes'], 'sha256': clip['sha256']}],
                    'Negative voice recording differs from its reference')
    require(len({clip['sha256'] for clip in clips.values()}) == 4, 'Voice recordings alias')


def check_actors(root, family, actors, cpu_sources):
    shared = {'capture_exchange.py', 'capture_business.py', 'voice_lifecycle_receipt.py',
              'voice_lifecycle_business.py', 'voice_sdk.py', 'voice_sdk.mjs', 'sdk.mjs'}
    driver = {'stage.py', 'issued_light.py', 'namespace.sh'}
    if family == 'python':
        driver.add('host_metrics.py')
    paths = {'actors/' + name for name in shared} | {family + '/actors/' + name for name in driver}
    require(actors.keys() == paths and all(sha(root / key) == actors[key] for key in paths),
            'Issued voice driver or transport source differs')
    require(all(actors['actors/' + Path(key).name] == digest for key, digest in cpu_sources.items()),
            'Issued voice transport differs from the CPU-checked source')


def replay(rows, indices, clips, summaries):
    remaining = iter(rows)
    clients = []
    for index in indices:
        sdk = CLIENTS[index]
        role, peer = ('alpha', 'beta') if index % 2 == 0 else ('beta', 'alpha')

        def take(label, action, owner, fields, clip, status):
            row = next(remaining, None)
            require(row is not None and (row['sdk'], row['label']) == (sdk, label),
                    'Missing or misattributed voice SDK call')
            return row

        clients.append(scenario(sdk, index, role, peer, clips, take))
    require(next(remaining, None) is None and clients == summaries,
            'Undeclared voice call or incorrect client transcript')
    return clients


def check_group(root, family, rows, identity, receipt_sha, cpu, diagnostic):
    indices = range(4, 6) if family == 'node' else range(4)
    n = 26 if family == 'node' else 54
    group_path = root / family / 'issued.json'
    business_path = root / family / 'business.json'
    require(sha(group_path) == receipt_sha, 'Issued voice execution receipt differs')
    group, business = read(group_path), read(business_path)
    revision, manifest, engine, ingress, profile, publication_sha, cpu_sha = identity
    require(group['status'] == business['status'] == 'PASS'
            and group['family'] == family and group['clients'] == [CLIENTS[i] for i in indices]
            and group['revision'] == business['publication'] == revision
            and group['manifest'] == business['manifest'] == manifest
            and (group['engine'], group['ingress'], group['qualified_profile_sha256']) == (engine, ingress, profile)
            and group['profile'] == 'light' and group['publication_sha256'] == publication_sha
            and group['cpu_sha256'] == cpu_sha and group['business_sha256'] == sha(business_path),
            'Voice business does not belong to the qualified package and SDK family')
    raw = (json.dumps(rows, indent=2, allow_nan=False) + '\n').encode()
    require(group['wire_sha256'] == business['wire_sha256'] == hashlib.sha256(raw).hexdigest()
            and len(rows) == group['requests'] == group['source_request_ids'] == business['sdk_requests'] == n
            and group['http_status_counts'] == Counter(str(row['status']) for row in rows),
            'The observed voice responses or request count differ')
    counts, limits = group['counts'], group['limits']
    require(counts['starts'] == counts['ingress_starts'] == counts['chats'] == 1
            and counts['sdk_requests'] == n and all(counts[k] <= limits[k] for k in counts)
            and datetime.fromisoformat(group['start_utc']) < datetime.fromisoformat(group['finish_utc'])
            and 0 < group['seconds'] <= limits['seconds'] and business['chat'] == group['chat'] == '42'
            and group['lease_status'] == 'COMPLETED' and DIGEST.fullmatch(group['lease_sha256'])
            and DIGEST.fullmatch(group['queries_sha256']) and group['all_samples'] > 0
            and group['sampler_reaped'] is True and group['ports_released'] is True
            and group['remaining_processes'] == group['model_exit'] == 0 and group['protected_files'] == 20,
            'Strict voice execution, core Chat or cleanup incomplete')
    check_actors(root, family, group['actors'], cpu['sources'])
    check_clips(group['clips'], cpu, diagnostic)
    replay(rows, indices, group['clips'], business['clients'])
    return group


def campaign(root, clients, catalog):
    require(tuple(clients) == CLIENTS, 'Unexpected SDK versions for custom voices')
    release = root.parent / 'serve-web-preview-content-20261201'
    delivery_path = release / 'delivery.json'
    delivery = read(delivery_path)
    for name in ('packages.json', 'profiles.json'):
        require(delivery['evidence_sha256'][name] == sha(release / name),
                'Issued voice package or profile qualification changed')
    package = read(release / 'packages.json')['roles']['primary']
    profile = read(release / 'profiles.json')['roles']['light']['record_sha256']
    pub = delivery['publication']
    index_path = root / 'issued.json'
    index = read(index_path)
    cpu_path = root / 'cpu-accept.json'
    cpu = read(cpu_path)
    require(index['status'] == pub['status'] == 'PASS' and pub['desired'] == 'STOPPED'
            and pub['model_starts'] == 0 and index['manifest'] == pub['primary'] == package['manifest']
            and index['engine'] == pub['engine'] == package['engine']
            and index['profile'] == 'light' and index['profile_record_sha256'] == profile
            and index['revision'] == pub['publication_revision']
            and index['publication_sha256'] == sha(delivery_path)
            and index['cpu_sha256'] == sha(cpu_path) and cpu['status'] == 'PASS_CPU_STOCK_SDK_NEGOTIATION'
            and cpu['tls_requests'] == 60 and cpu['model_starts'] == cpu['live_service_requests'] == 0,
            'Voice campaign lacks issued engine, capacity or independent SDK evidence')
    require(index['chronological_groups'] == ['node', 'python']
            and index['group_receipts'].keys() == {'node', 'python'}
            and index['wire_sha256'] == sha(root / 'wire.json'), 'Missing voice family or wire identity')
    rows = read(root / 'wire.json')
    identity = (index['revision'], index['manifest'], index['engine'], package['entry'], profile,
                index['publication_sha256'], index['cpu_sha256'])
    diagnostic = read(root.parent / 'serve-voice-identity-diagnostic-20261119/index.json')
    node = check_group(root, 'node', rows[:26], identity, index['group_receipts']['node'], cpu, diagnostic)
    python = check_group(root, 'python', rows[26:], identity, index['group_receipts']['python'], cpu, diagnostic)
    require(node['clips'] == python['clips'] and node['lease_sha256'] != python['lease_sha256']
            and datetime.fromisoformat(node['finish_utc']) <= datetime.fromisoformat(python['start_utc'])
            and len({row['trace'] for row in rows}) == len(rows) == index['requests'] == 80
            and index['distinct_sdks'] == 6 and index['starts'] == index['independent_chats'] == 2,
            'Voice observations overlap or include an unobserved client')
    packets = [(r['sdk'], dict(method=r['method'], path=r['path'], status=r['status'],
                               trace=r['trace'], query=urlencode(r['query']))) for r in rows]
    successes = {(sdk, catalog.match(wire, client=sdk)) for sdk, wire in packets if wire['status'] == 200}
    counts = dict(Counter(str(r['status']) for r in rows))
    require(len(successes) == 54 and len({key for _, key in successes}) == 9
            and all(key is not None for _, key in successes)
            and counts == index['http_status_counts'] == {'200': 54, '404': 24, '400': 2},
            'Successful voice methods or expected SDK error cases differ')
    source = dict(revision=index['revision'], manifest=index['manifest'], requests=len(rows),
                  transport='Six stock SDKs on native TLS using the issued light profile; owned Speech independently transcribed and revoked',
                  receipt=str(index_path.relative_to(root.parent)), receipt_sha256=sha(index_path),
                  wire_sha256=index['wire_sha256'])
    return 'issued-custom-voices', packets, counts, source
