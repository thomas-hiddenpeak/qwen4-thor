"""Tie each SDK acceptance, transfer and recorded-session fork to its physical peer."""
from collections import Counter
import hashlib
import json
import re

from .producer_sdk_evidence import require
from .render_sdk_matrix import sha

LEGACY_LIVE = {'python-2.8.1', 'python-2.33.0', 'node-6.34.0'}
EMPTY = hashlib.sha256(b'').hexdigest()


def rows_for_sessions(wire, source_id, clients, catalog):
    by_trace = {row['trace']: row for row in wire['rows']}
    require(len(wire['rows']) == len(by_trace) == 48, 'Duplicate or missing SDK exchange')
    packets = []
    children, handles, transactions, notices, combinations = set(), set(), set(), set(), set()

    def pair(traces, sdk, family, operation, handle):
        route = '/live/sessions/' if family == 'live' else '/realtime/calls/'
        parameter = '{session_id}' if family == 'live' else '{call_id}'
        path = '/v1' + route + handle + '/' + operation
        catalog_path = route + parameter + '/' + operation
        mode = 'generic' if family == 'live' and sdk in LEGACY_LIVE else 'resource'
        require(sdk in clients and (sdk, family, operation) not in combinations and len(traces) == 2,
                'Unexpected SDK, operation or repeated business case')
        combinations.add((sdk, family, operation))
        requests = []
        for index, trace in enumerate(traces):
            require(re.fullmatch(r'req-[0-9a-f]{32}', trace) and trace in by_trace, 'Unbound request')
            row = by_trace.pop(trace)
            success = index == 1
            code = (201 if operation == 'fork' else 200) if success else 404
            require((row['sdk'], row['family'], row['action'], row['role'], row['method'], row['path'],
                     row['query'], row['status']) == (sdk, family, operation, 'alpha' if success else 'beta',
                                                      'POST', path, '', code), 'Scope, route or status differs')
            lang, version = sdk.split('-', 1)
            require((row['mode'], row['lang'], row['version']) ==
                    (mode, 'js' if lang == 'node' else 'python', version) and
                    catalog.match(row, client=sdk) == ('POST', catalog_path), 'SDK method differs')
            require(all(re.fullmatch(r'[0-9a-f]{64}', row[k]) for k in ('request_sha256', 'reply_sha256')) and
                    row['request_sha256'] != EMPTY and (row['bytes'] == 0) == (code == 200) and
                    (row['reply_sha256'] == EMPTY) == (code == 200), 'Missing request or incorrect response body')
            error = None if success else ('object_not_found' if operation == 'fork' else 'not_found')
            require(row['error'] == error, 'Incorrect error response')
            requests.append(row['request_sha256'])
            packets.append((sdk, row))
        require(len(set(requests)) == 1, 'Authorization comparison used different request bodies')

    require(re.fullmatch(r'live_[0-9a-f]{32}', source_id) and len(wire['forks']) == len(clients),
            'Recorded session identity or fork count differs')
    for fork in wire['forks']:
        child = fork['child']
        require(fork['source'] == source_id and re.fullmatch(r'live_[0-9a-f]{32}', child) and
                child != source_id and child not in children and fork['secure_data_channel'] is True and
                fork['loopback_candidates'] > 0 and fork['permission'] == 'live_client_event_forbidden' and
                fork['successful_events'] == ['session.started', 'error', 'session.closed'],
                'Missing independent fork, guarded event or terminal')
        children.add(child)
        pair([fork['foreign'], fork['owner']], fork['sdk'], 'live', 'fork', source_id)

    require(len(wire['incoming']) == 2 * len(clients), 'Incomplete carrier dialogs')
    for call in wire['incoming']:
        family, ids, token = call['family'], call['handles'], call['transaction']
        require(family in ('live', 'realtime') and set(ids) == {'live', 'realtime'} and
                re.fullmatch(r'live_[0-9a-f]{32}', ids['live']) and re.fullmatch(r'rtc_[0-9a-f]{32}', ids['realtime']) and
                not handles.intersection(ids.values()) and re.fullmatch(r'[0-9a-f]{24}', token) and
                token not in transactions, 'Repeated or invalid physical call')
        handles.update(ids.values())
        transactions.add(token)
        require(call['srtp_opus'] is True and call['carrier_packets'] == 4 and
                call['invite'] == [180, 200, 'ACK'] and call['bye'] == 200 and
                call['transfer'] == ([202, 'NOTIFY', 200] if family == 'realtime' else []),
                'Incomplete carrier handshake, RTP or onward delivery')
        hooks = call['notifications']
        require(len(hooks) == 2 and {e['type'] for e in hooks} ==
                {'live.transport.incoming', 'realtime.call.incoming'}, 'Missing signed notifications')
        for hook in hooks:
            handle = ids['live' if hook['type'] == 'live.transport.incoming' else 'realtime']
            require(hook['id'] == 'evt_' + handle.split('_', 1)[1] and hook['id'] not in notices and
                    re.fullmatch(r'[0-9a-f]{64}', hook['sha256']), 'Webhook identity differs')
            notices.add(hook['id'])
        traces = call['traces']
        require(len(traces) == (4 if family == 'realtime' else 2), 'Missing call controls')
        pair(traces[:2], call['sdk'], family, 'accept', ids[family])
        if family == 'realtime':
            pair(traces[2:], call['sdk'], family, 'refer', ids[family])
    require(not by_trace and len(combinations) == 4 * len(clients), 'Incomplete request attribution')
    return packets


def campaign(directory, clients, catalog):
    receipt = directory / 'issued.json'
    public = json.loads(receipt.read_bytes())
    prior = directory.parent / 'serve-live-outbound-sip-20261201'
    published = json.loads((prior / 'delivery.json').read_bytes())
    bundle = json.loads((prior / 'packages.json').read_bytes())
    publication = published['publication']
    require(publication['status'] == 'PASS' and public['revision'] == publication['publication_revision'] == 640
            and public['engine'] == publication['engine'] == bundle['engine']
            and public['manifest'] == publication['primary'] and public['delivery_sha256'] == sha(prior/'delivery.json')
            and sha(prior/'packages.json') == published['evidence_sha256']['packages.json']
            and public['workers'] == bundle['optional_media_package']['workers'], 'Registered media release differs')
    require(public['wire_sha256'] == sha(directory/'wire.json') and public['cpu_sha256'] == sha(directory/'cpu.json')
            and set(public['actors']) == {'issued_forks.py', 'fork_namespace.sh', 'controls.py', 'controls.mjs',
                 'wire_cpu.py', 'issued_incoming.py', 'incoming_namespace.sh', 'issued_forks_before_drain.py'}
            and all(sha(directory/'actors'/n) == h for n,h in public['actors'].items()), 'Reader or receipt drift')
    phases = public['stages']
    require([s['stage'] for s in phases] == ['fork-01','fork-02','fork-03','incoming-01']
            and [s['http_requests'] for s in phases] == [2,4,10,36]
            and [s['result'] == 'PASS' for s in phases] == [False,False,True,True]
            and [s['lease'] == 'COMPLETED' for s in phases] == [False,False,True,True]
            and all(s['engine'] == public['engine'] and s['manifest'] == public['manifest'] and
                    s['workers'] == public['workers'] and s['model_starts'] == 1 and s['monitor_samples'] > 0 and
                    s['protected_files'] == 20 and s['default_unchanged'] and s['ports_released'] and not s['remaining']
                    for s in phases), 'Incomplete device, failure or cleanup records')
    failures = public['pairing_exclusions']
    require([r['status'] for r in failures['recording_disabled']] == [404,404] and
            [r['status'] for r in failures['prior_owner_still_draining']] == [404,429] and
            failures['prior_owner_still_draining'][-1]['error'] == 'client_capacity_exhausted' and
            public['raw_sdk_requests'] == sum(s['http_requests'] for s in phases) == 52 and
            public['paired_sdk_requests'] == 48 and public['independent_chats'] == ['42','42'], 'Missing original outcomes')
    evidence = public['receipts']
    require(evidence['sip_dialogs'] == 12 and evidence['sip_authenticated_webhooks'] == 24 and
            evidence['sip_onward_answered'] == 6 and evidence['retention_unchanged'] and evidence['state_answer']=='rev426'
            and len(evidence['source_objects']) == 7 and set(evidence['drains']) == set(clients)-{'python-2.8.1'} and
            all(v['final_occupancy'] == 0 and v['final_free_sequences'] == 1 for v in evidence['drains'].values()),
            'Missing recorded state, admission drain or carrier confirmations')
    wire = json.loads((directory/'wire.json').read_bytes())
    packets = rows_for_sessions(wire, evidence['record_id'], clients, catalog)
    require({r['trace'] for _,r in packets}.isdisjoint(r['trace'] for group in failures.values() for r in group),
            'Failed exchanges cannot also demonstrate a completed business case')
    statuses = dict(Counter(str(row['status']) for _,row in packets))
    source = dict(revision=public['revision'], manifest=public['manifest'], requests=len(packets),
                  transport='Native HTTPS, authenticated private SIP carrier and encrypted WebRTC forks',
                  receipt=str(receipt.relative_to(directory.parent)), receipt_sha256=sha(receipt),
                  wire_sha256=public['wire_sha256'])
    return 'incoming-calls-and-recorded-forks', packets, statuses, source
