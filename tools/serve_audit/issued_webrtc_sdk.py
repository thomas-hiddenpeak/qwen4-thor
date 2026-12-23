"""Attribute actual Realtime SDP and call controls to their authenticated incoming SDK exchange."""
from collections import Counter
import hashlib
import json
import re

from .producer_sdk_evidence import require
from .render_sdk_matrix import sha


def call_rows(calls, rows, clients, catalog):
    empty = hashlib.sha256(b'').hexdigest()
    require(len(calls)==len(clients) and len(rows)==4*len(clients) and
            {call['sdk'] for call in calls}==set(clients),'Six distinct SDK calls are required')
    calls_seen, sessions, traces = set(), set(), set()
    packets = []
    for i, call in enumerate(calls):
        sdk, call_id, session = call['sdk'],call['id'],call['session']
        require(re.fullmatch(r'rtc_[A-Za-z0-9_-]+',call_id) and call_id not in calls_seen and
                re.fullmatch(r'sess_[A-Za-z0-9_-]+',session) and session not in sessions and
                call['initial_settings_accepted'] is True and call['protected_update'] is True and
                call['ice_loopback_candidates']>0 and call['data_events']>=3 and
                (call['foreign'],call['hangup'],call['retired'])==(404,200,404) and
                call['application_reply']==('42' if sdk=='python-3.55.1' else None),
                'Incomplete encrypted call or wrong scoped outcome')
        calls_seen.add(call_id)
        sessions.add(session)
        expected=[('create','alpha',201),('hangup','beta',404),('hangup','alpha',200),('hangup','alpha',404)]
        for row,(action,role,status) in zip(rows[4*i:4*i+4],expected,strict=True):
            create=action=='create'
            base='/realtime/calls'
            route=base if create else base+'/{call_id}/hangup'
            uri='/v1'+(base if create else base+'/'+call_id+'/hangup')
            lang,version=sdk.split('-',1)
            mode='generic' if create and sdk=='node-6.34.0' else 'resource'
            require((row['sdk'],row['role'],row['action'],row['method'],row['path'],row['query'],row['status'])==
                    (sdk,role,action,'POST',uri,'',status) and catalog.match(row,client=sdk)==('POST',route),
                    'Incorrect public call route or ownership')
            require((row['mode'],row['version'],row['lang'])==(mode,version,'js' if lang=='node' else 'python')
                    and re.fullmatch(r'req-[0-9a-f]{32}',row['trace']) and row['trace'] not in traces and
                    all(re.fullmatch(r'[a-f0-9]{64}',row[key]) for key in ('request_sha256','reply_sha256')),
                    'Unattributed SDK accessor or duplicate exchange')
            traces.add(row['trace'])
            if create:
                require(row['location']=='/v1/realtime/calls/'+call_id and row['request_sha256']!=empty and
                        row['bytes']>0 and row['reply_sha256']!=empty and row['content_type'].split(';',1)[0]==
                        ('multipart/form-data' if call['configured'] else 'application/sdp'),
                        'Missing SDP negotiation or incorrect call identity')
            else:
                require(row['request_sha256']==empty and
                        ((row['bytes']==0 and row['reply_sha256']==empty and row['error'] is None)
                         if status==200 else (row['bytes']>0 and row['reply_sha256']!=empty and row['error']=='not_found')),
                        'Incorrect empty hangup or retired-call response')
            packets.append((sdk,row))
    require(sum(call['configured'] is True for call in calls)==3 and
            sum(call['configured'] is False for call in calls)==3, 'Both offer encodings are required')
    return packets


def campaign(directory,clients,catalog):
    receipt,wire,cpu = (directory/name for name in ('issued.json','wire.json','cpu.json'))
    public=json.loads(receipt.read_bytes())
    released=directory.parent/'serve-live-outbound-sip-20261201'
    binding=json.loads((released/'delivery.json').read_bytes())
    publication=binding['publication']
    media=json.loads((released/'packages.json').read_bytes())
    profile=json.loads((released/'profiles.json').read_bytes())
    verify=public['verification']
    require(public['revision']==publication['publication_revision']==640 and publication['status']=='PASS'
            and public['engine']==publication['engine']==media['engine'] and public['manifest']==publication['primary']
            and public['ingress']==profile['ingress'] and public['worker']==media['optional_media_package']['workers']['q4t-live-webrtc']
            and public['delivery_sha256']==sha(released/'delivery.json') and sha(released/'packages.json')==binding['evidence_sha256']['packages.json']
            and sha(released/'profiles.json')==binding['evidence_sha256']['profiles.json'],
            'Call resource and signed release differ')
    actors={'issued_calls.py','issued_calls_namespace.sh','create_reader.py','create_reader.mjs',
            'hangup_reader.py','hangup_reader.mjs'}
    require(set(public['actors'])==actors and all(sha(directory/'actors'/name)==h for name,h in public['actors'].items()),
            'SDK, namespace or media actor has changed')
    require(verify['status']=='PASS' and verify['lease']=='COMPLETED' and verify['monitor_samples']>0
            and verify['worker_reaped'] is True and verify['model_context_observed'] is True
            and verify['model_starts']==verify['ingress_starts']==verify['application_responses']==verify['chats']==1
            and verify['calls']==verify['roundtrips']==6 and verify['sdk_requests']==24 and
            verify['ports_released'] is True and verify['default_unchanged'] is True and verify['remaining']==[]
            and verify['egress'] is False and verify['wire_sha256']==sha(wire) and public['cpu_sha256']==sha(cpu),
            'Incomplete model, authenticated call or cleanup evidence')
    checks=json.loads(cpu.read_bytes())
    require(checks['model_starts']==checks['production_requests']==0 and
            checks['media']['worker_sha256']==public['worker'] and checks['runtime_view']['software_plugins']==12
            and checks['media']['camera_socket_or_gpu_device_accesses']==0, 'CPU fixture or optional worker differs')
    data=json.loads(wire.read_bytes())
    require(data['chat']=='42','Independent core request failed')
    packets=call_rows(data['calls'],data['rows'],clients,catalog)
    codes=dict(Counter(str(row['status']) for _,row in packets))
    require(codes=={'201':6,'200':6,'404':12},'Incomplete set of scoped call results')
    source=dict(revision=public['revision'],manifest=public['manifest'],requests=len(packets),
                transport='Native HTTPS, private loopback ICE, encrypted WebRTC data channel',
                receipt=str(receipt.relative_to(directory.parent)),receipt_sha256=sha(receipt),wire_sha256=sha(wire))
    return 'realtime-webrtc-call-controls',packets,codes,source
