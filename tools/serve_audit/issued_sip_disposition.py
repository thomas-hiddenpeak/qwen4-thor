"""Bind a scoped SDK rejection to one actual carrier transaction and its final ACK."""
from collections import Counter
import hashlib
import json
import re

from .producer_sdk_evidence import require
from .render_sdk_matrix import sha


def campaign(directory, clients, catalog):
    receipt = directory/'issued.json'
    proof = json.loads(receipt.read_bytes())
    publication = json.loads((directory.parent/'serve-realtime-credential-contract-20261130'/
                              'delivery.json').read_bytes())['publication']
    runtime = proof['runtime']
    verify = proof['verification']
    require(proof['revision'] == publication['publication_revision'] == verify['issued'] == 638
            and proof['manifest'] == publication['primary'] and proof['engine'] == publication['engine']
            == runtime['binary_sha256'] and runtime['default_unchanged']
            and runtime['status'] == verify['status'] == 'PASS', 'SIP issuance or engine identity differs')
    require(runtime['counts']['starts'] == runtime['counts']['ingress_starts'] == verify['starts'] == 1
            and runtime['counts']['chats'] == verify['chats'] == 1 and verify['ports_free']
            and proof['cleanup'] == dict(remaining=[],model_exit=0,ports_released=True,lease_continuously_held=True)
            and verify['healthy_nvml_samples'] > 0, 'SIP lifecycle receipt differs')
    require(all(sha(directory/'actors'/name) == digest for name,digest in proof['actors'].items())
            and len(proof['actors']) == 5, 'SDK actor identity differs')
    wire = directory/'wire.json'
    require(sha(wire) == verify['wire_sha256'], 'Carrier or SDK capture changed')
    data = json.loads(wire.read_bytes())
    require(data['chat'] == '42' and data['before']['ready'] == data['after']['ready'] == 1
            and data['before']['webhooks_delivered'] == 0 and data['after']['webhooks_delivered'] == 24
            and data['after']['webhook_failures'] == data['after']['activation_failures'] == 0,
            'Missing carrier notifications or healthy Chat')
    packets, seen, traces, notices, handles, transactions = [], set(), set(), set(), set(), set()
    empty = hashlib.sha256(b'').hexdigest()
    for case in data['cases']:
        actor, ids, token = case['sdk'], case['handles'], case['transaction']
        sdk, family = actor['sdk'], actor['family']
        require(sdk in clients and family in ('live','realtime') and (sdk,family) not in seen,
                'Missing or repeated SDK family')
        seen.add((sdk,family))
        require(re.fullmatch(r'[a-f0-9]{24}',token) and token not in transactions and
                case['carrier'] == ['INVITE',180,486,'ACK'] and verify['physical_disposition'] == 486,
                'No matching physical rejection and acknowledgement')
        transactions.add(token)
        require(set(ids) == {'live','realtime'} and re.fullmatch(r'live_[a-f0-9]{32}',ids['live'])
                and re.fullmatch(r'rtc_[a-f0-9]{32}',ids['realtime']) and not handles.intersection(ids.values())
                and actor['id'] == ids[family], 'Call handles differ or were reused')
        handles.update(ids.values())
        notice = case['notifications']
        require([n['type'] for n in notice] == ['live.transport.incoming','realtime.call.incoming'] and
                all(re.fullmatch(r'evt_[a-f0-9]{32}',n['id']) and re.fullmatch(r'[a-f0-9]{64}',n['sha256'])
                    for n in notice), 'Independent signed notifications required')
        notices.update(n['id'] for n in notice)
        old = ('python-2.8.1','python-2.33.0','node-6.34.0')
        require(actor['mode'] == ('generic' if family=='live' and sdk in old else 'resource'),
                'Official SDK accessor differs')
        lang, version = sdk.split('-',1)
        route = '/live/sessions/{session_id}/reject' if family=='live' else '/realtime/calls/{call_id}/reject'
        prefix = '/v1'+route[:route.index('{')]
        require(len(actor['rows']) == 3,'Three request exchanges required per call')
        for row,(role,status) in zip(actor['rows'],(('peer',404),('owner',200),('owner',404)),strict=True):
            require((row['method'],row['path'],row['query'],row['role'],row['status'],row['status_code']) ==
                    ('POST',prefix+ids[family]+'/reject','',role,status,486)
                    and catalog.match(row,client=sdk) == ('POST',route), 'Role or public route differs')
            require(re.fullmatch(r'req-[a-f0-9]{32}',row['trace']) and row['trace'] not in traces
                    and row['lang'] == ('js' if lang=='node' else 'python') and row['version']==version
                    and re.fullmatch(r'[a-f0-9]{64}',row['request_sha256'])
                    and re.fullmatch(r'[a-f0-9]{64}',row['reply_sha256']), 'Request attribution differs')
            require((row['bytes']==0 and row['reply_sha256']==empty and row['error'] is None) if status==200
                    else (row['bytes']>0 and row['reply_sha256']!=empty and row['error']=='not_found'),
                    'Unexpected successful or retired call response')
            traces.add(row['trace'])
            packets.append((sdk,row))
    codes=dict(Counter(str(row['status']) for _,row in packets))
    require(len(seen)==len(transactions)==verify['calls']==runtime['counts']['calls']==12
            and len(handles)==len(notices)==24 and len(traces)==verify['requests']==runtime['counts']['sdk_requests']==36
            and codes=={'200':12,'404':24}, 'Incomplete SIP disposition campaign')
    source=dict(revision=proof['revision'],manifest=proof['manifest'],requests=len(packets),
                transport='native TLS, client-scoped SIP over mutual TLS, signed incoming notifications',
                receipt=str(receipt.relative_to(directory.parent)),receipt_sha256=sha(receipt),
                wire_sha256=sha(wire))
    return 'sip-carrier-disposition',packets,codes,source
