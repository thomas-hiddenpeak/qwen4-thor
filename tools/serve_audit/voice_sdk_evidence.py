"""Associate voice lifecycle replies with the SDK and service generation that sent them."""
from collections import Counter
import json

from tools.native_tts.voice_deletion_profiles import check, operations

from .producer_sdk_evidence import capture, require
from .render_sdk_matrix import sha


def device_calls(rows):
    clients = ('python-3.42.1', 'python-3.55.1', 'node-7.47.0')
    require({r['sdk'] for r in rows} == set(clients), 'Unexpected voice SDK identity')
    used = set()
    for sdk in clients:
        wires = [r for r in rows if r['sdk'] == sdk]
        chat = sdk == 'python-3.55.1'
        require(len(wires) == 6 + chat, 'Voice SDK call count differs')
        consent = wires[0]['reply']['id']
        voice = wires[3]['reply']['id']
        require(consent.startswith('cons_') and voice.startswith('voice_')
                and not used.intersection((consent, voice)), 'Voice fixture identities overlap')
        used.update((consent, voice))
        for row, (_, method, path, status) in zip(wires[:6], operations((consent, voice)), strict=True):
            require((row['method'], row['path'], row['status']) == (method, path, status),
                    'Wrong voice operation or status')
            if status == 404:
                require(row['reply']['error']['code'] == 'object_not_found' and 'id' not in row['reply'],
                        'Unexpected missing voice response')
        require(wires[0]['reply']['object'] == 'audio.voice_consent'
                and wires[2]['reply'] == dict(id=consent, object='audio.voice_consent', deleted=True)
                and wires[3]['reply'] == dict(id=voice, object='audio.voice.deleted', deleted=True)
                and all(wires[i]['reply']['deleted'] is True for i in (2, 3)),
                'Unexpected typed voice or consent deletion')
        if chat:
            r = wires[-1]
            require((r['method'], r['path'], r['status']) == ('POST','/v1/chat/completions',200)
                    and r['reply']['choices'][0]['message']['content'].strip() == '42',
                    'Voice SDK never completed the independent Chat')
        yield sdk, wires


def recovered_calls(directory, role, run, publication):
    before, after = run['before'], run['after']
    generations = run['generations']
    require(len(generations) == 2 and 0 < generations[0] < generations[1]
            and run['work']['starts'] == 2 and run['work']['all_owned_processes_gone']
            and run['work']['ports_free'] and run['work']['default_unchanged']
            and run['independent_chat'] == '42' and run['preserved_first_revocation']
            and before['consent'] == after['survivor'] and after['consent'] == before['survivor']
            and before['consent'] != after['consent'] and before['voice'] != after['voice'],
            'Incomplete voice recovery or different surviving identity')
    if role == 'primary':
        require(run['fallback_manifest'] == publication['fallback'], 'Voice takeover package differs')
    groups = []
    traces = set()
    for number, (phase, claim) in enumerate((('prepare',before),('restore',after))):
        wire = directory/'sdk-wire'/f'{role}-{phase}.json'
        actor = capture(wire, claim['actor_sha256'])
        rows = actor['rows']
        require(claim['mode'] == actor['mode'] == phase and actor['sdk'] == '3.55.1'
                and len(rows) == 7, 'Unexpected recovery SDK actor')
        check(rows[:6], (claim['consent'], claim['voice']))
        look = rows[-1]
        require((look['client'], look['method'], look['path'], look['status']) ==
                ('alpha','GET','/v1/audio/voice_consents/'+claim['survivor'],404 if number else 200),
                'Cross-generation consent read missing')
        if number:
            require(look['body']['error']['code'] == 'object_not_found'
                    and groups[0][1][-1]['body'] == rows[0]['body'], 'Surviving consent content changed')
        else:
            require(look['body']['id'] == claim['survivor'], 'Wrong surviving consent')
        observed = claim['traces']
        require(len(observed) == 8 and observed[1:] == [r['trace'] for r in rows]
                and all(isinstance(t,str) and t for t in observed) and len(set(observed)) == 8
                and not traces.intersection(observed), 'Voice control or SDK request IDs differ')
        traces.update(observed)
        serving = 'fallback' if number else role
        groups.append((phase, rows, dict(generation=generations[number], manifest=publication[serving],
            incident='gateway' if role == 'primary' else 'model', direct_http_controls=1,
            wire=str(wire.relative_to(directory.parent)), wire_sha256=claim['actor_sha256'])))
    require(len(traces) == run['traces'], 'Wrong managed voice request total')
    return groups


def voice_campaigns(directory):
    release = directory/'delivery.json'
    delivery = json.loads(release.read_bytes())
    publication = delivery['publication']
    hashes = delivery['sdk_evidence']
    device = capture(directory/'device.json', hashes['device.json'])
    prior = json.loads((directory/delivery['previous_delivery']).read_bytes())['publication']
    capacity = capture(directory/'capacity.json', delivery['capacity_receipt_sha256'])
    guarded = device['guarded_run']
    run = guarded['runtime']
    require(publication['status'] == device['status'] == run['status'] == 'PASS'
            and device['phase'] == 'candidate_real_native_tls'
            and capacity['engine'] == device['candidate_engine'] == publication['engine']
            and capacity['ingress'] == device['ingress']
            and prior['publication_revision'] == device['revision_of_registered_predecessor'] == delivery['previous_revision']
            and prior['primary'] == device['predecessor_package']
            and guarded['backend'] == 'nvml' and guarded['strict_lease_status'] == 'COMPLETED'
            and guarded['queries'] > 0 and run['starts'] == 1 and run['model_exit'] == 0
            and run['ports_free'] and run['unchanged_default'], 'Voice candidate or release identity differs')
    wire = directory/'requests.json'
    rows = capture(wire, hashes['requests.json'])
    require(hashes['requests.json'] == device['request_file_sha256'] and len(rows) == run['requests'] == 19,
            'Voice candidate capture differs')
    common = dict(revision=publication['publication_revision'], engine=publication['engine'], ingress=capacity['ingress'],
                  delivery=directory.name+'/delivery.json', delivery_sha256=sha(release))
    for sdk, packets in device_calls(rows):
        meta = dict(common, sdk=sdk, requests=len(packets), transport='authenticated native TLS',
                    observed='candidate engine before issuance', registered_revision=prior['publication_revision'],
                    registered_manifest=prior['primary'], wire=directory.name+'/requests.json', wire_sha256=sha(wire),
                    receipt=directory.name+'/device.json', receipt_sha256=hashes['device.json'])
        yield 'voice-tls-'+sdk, [(sdk,r) for r in packets], Counter(str(r['status']) for r in packets), meta
    managed_path = directory/'managed.json'
    managed = capture(managed_path, delivery['short_receipt_sha256'])
    require(managed['status'] == 'PASS', 'Voice recovery did not pass')
    for role in ('primary','fallback'):
        bundle = managed['packages'][role]
        require(bundle['manifest'] == publication[role] and bundle['engine'] == publication['engine']
                and bundle['ingress'] == capacity['ingress'], 'Managed voice package differs')
        sdk = 'python-3.55.1'
        for phase, packets, entry in recovered_calls(directory, role, managed['roles'][role], publication):
            meta = dict(common, **entry, sdk=sdk, requests=len(packets), initial_manifest=publication[role],
                        observed='qualified package before issuance', transport='authenticated native loopback HTTP',
                        phase=phase, receipt=directory.name+'/managed.json', receipt_sha256=sha(managed_path))
            yield f'voice-{role}-{phase}', [(sdk,r) for r in packets], Counter(str(r['status']) for r in packets), meta
