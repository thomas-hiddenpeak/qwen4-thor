"""Check six official SDKs against a released native outbound SIP deployment."""
from collections import Counter
import hashlib
import json
import re

from .producer_sdk_evidence import require
from .render_sdk_matrix import sha


def call_rows(calls, rows, clients, catalog):
    expected = (('create', 'alpha', 201), ('refer', 'beta', 404),
                ('refer', 'alpha', 200), ('hangup', 'alpha', 200))
    legacy = {'python-2.8.1', 'python-2.33.0', 'node-6.34.0'}
    require(len(calls) == len(clients) and len(rows) == 4 * len(clients) and
            {call['sdk'] for call in calls} == set(clients),
            'Expected one outbound phone call per SDK')
    empty = hashlib.sha256(b'').hexdigest()
    ids, traces, packets = set(), set(), []
    for index, call in enumerate(calls):
        sdk, session = call['sdk'], call['id']
        require(re.fullmatch(r'live_[a-f0-9]{32}', session) and session not in ids
                and call['created_before_carrier_reply'] is True and
                (call['refer_challenge'], call['refer_final'], call['notify'],
                 call['bye_challenge'], call['bye_final'], call['cross_scope'])
                == (407, 202, 200, 401, 200, 404), 'Carrier transaction or session differs')
        ids.add(session)
        lang, version = sdk.split('-', 1)
        group = rows[4*index:4*index+4]
        create, foreign_transfer, owner_transfer, hangup = group
        require(create['request_sha256'] != empty and
                foreign_transfer['request_sha256'] == owner_transfer['request_sha256'] != empty and
                hangup['request_sha256'] == empty,
                'The two transfer requests must carry the same destination')
        for row, (action, role, status) in zip(group, expected, strict=True):
            path, route = '/v1/live/sessions', '/live/sessions'
            if action != 'create':
                path += '/' + session + '/' + action
                route += '/{session_id}/' + action
            require((row['sdk'], row['lang'], row['version'], row['mode']) ==
                    (sdk, 'js' if lang == 'node' else 'python', version,
                     'generic' if sdk in legacy else 'resource'), 'SDK identity differs')
            require((row['action'], row['role'], row['method'], row['path'], row['query'],
                     row['status']) == (action, role, 'POST', path, '', status) and
                    catalog.match(row, client=sdk) == ('POST', route), 'Wrong scoped HTTP operation')
            require(re.fullmatch(r'req-[0-9a-f]{32}', row['trace']) and row['trace'] not in traces and
                    all(re.fullmatch(r'[a-f0-9]{64}', row[k]) for k in ('request_sha256', 'reply_sha256')),
                    'Invalid HTTP identity or payload digest')
            traces.add(row['trace'])
            if status == 201:
                require(row['bytes'] > 0 and row['reply_sha256'] != empty and row.get('reply') ==
                        {'session': {'id': session}, 'transport': {'type': 'sip'}}, 'Missing created call')
            elif status == 404:
                require(row['bytes'] > 0 and row['reply_sha256'] != empty and
                        row['reply']['error']['code'] == 'not_found', 'Cross-client transfer exposed the call')
            else:
                require(row['bytes'] == 0 and row['reply_sha256'] == empty and 'reply' not in row,
                        'Unexpected successful transfer or hangup response')
            packets.append((sdk, row))
    return packets


def campaign(directory, clients, catalog):
    proof_file = directory/'issued-dial-sdk.json'
    wire_file = directory/'issued-dial-wire.json'
    release_file = directory/'delivery.json'
    proof = json.loads(proof_file.read_bytes())
    release = json.loads(release_file.read_bytes())
    issued = release['publication']
    verify = proof['verification']
    profiles_file = directory/'profiles.json'
    packages_file = directory/'packages.json'
    profiles = json.loads(profiles_file.read_bytes())
    packages = json.loads(packages_file.read_bytes())
    require(issued['status'] == 'PASS' and issued['desired'] == 'STOPPED' and
            issued['model_starts'] == 0 and
            proof['revision'] == issued['publication_revision'] == 640 and
            proof['delivery_sha256'] == sha(release_file) and proof['manifest'] == issued['primary'] and
            release['evidence_sha256']['profiles.json'] == sha(profiles_file) and
            release['evidence_sha256']['packages.json'] == sha(packages_file) and
            proof['engine'] == issued['engine'] == profiles['candidate'] == packages['engine'] and
            proof['ingress'] == profiles['ingress'] and
            proof['workers'] == packages['optional_media_package']['workers'],
            'Issued binary or media binding differs')
    actors = {'issued-dial-sdk.py', 'issued-dial-namespace.sh', 'dial-sdk-carrier.py',
              'early-http-carrier.py', 'dial-sdk-reader.py', 'dial-sdk-reader.mjs'}
    require(set(proof['actors']) == actors and all(sha(directory/'actors'/key) == digest
            for key, digest in proof['actors'].items()), 'Unbound client or carrier program')
    require(verify['wire_sha256'] == sha(wire_file) and verify['status'] == 'PASS' and
            verify['model_starts'] == verify['ingress_starts'] == verify['independent_chats'] == 1
            and verify['lease'] == 'COMPLETED' and verify['worker_reaped'] is True and
            verify['monitor_samples'] > 0 and verify['model_context_observed'] is True and
            verify['owned_remaining'] == [] and verify['ports_free'] is True and
            verify['default_unchanged'] is True and verify['egress'] is False,
            'Incomplete issued business or cleanup evidence')
    wire = json.loads(wire_file.read_bytes())
    require(wire['chat'] == '42' and len(wire['calls']) == verify['calls'] == 6 and
            len(wire['rows']) == verify['requests'] == 24, 'Incomplete six-client campaign')
    packets = call_rows(wire['calls'], wire['rows'], clients, catalog)
    codes = dict(Counter(str(row['status']) for _, row in packets))
    require(codes == {'200': 12, '201': 6, '404': 6}, 'Incomplete scoped SIP responses')
    source = dict(revision=proof['revision'], manifest=proof['manifest'], requests=len(packets),
                  transport='Native HTTPS and WSS, isolated authenticated SIPS carrier',
                  receipt=str(proof_file.relative_to(directory.parent)), receipt_sha256=sha(proof_file),
                  wire_sha256=sha(wire_file))
    return 'outbound-sip-call-control', packets, codes, source
