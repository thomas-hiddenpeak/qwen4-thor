"""Qualify native SIP dialing and durable audio across both registered capacities."""
import os
from pathlib import Path
import re
import socket
import subprocess

from tools.serve_live import outbound_handoff as actor
from tools.serve_recovery import profile_live_reuse as history, profile_record
from tools.serve_service import package

KEY = 'outbound_sip_handoff'
ROOT = Path(__file__).resolve().parents[2]
PROOF = ROOT/'docs/evidence/serve-live-outbound-sip-20261201/connected-audio.json'
PUBLICATION = ROOT/'docs/evidence/serve-realtime-credential-contract-20261130/delivery.json'
SOURCES = (Path(__file__), Path(actor.__file__), PROOF, PUBLICATION,
           ROOT/'tools/serve_live/profile_acceptance.py', ROOT/'tools/serve_live/profile_qualification.py',
           ROOT/'tools/serve_live/worker_binding_acceptance.py', ROOT/'tools/serve_live/package_workers.py',
           ROOT/'tools/serve_live/test_sip_media.py', ROOT/'tools/serve_live/test_sip_outbound.py',
           ROOT/'tools/serve_responses/environment_lifecycle_profiles.py')
DIAL = dict(trunk='transport.trunk', scheme='sips', ring_timeout_seconds=180, connected_timeout_seconds=7200)


def prepare(out, build, deployment, installed):
    from tools.serve_responses import environment_lifecycle_profiles as lifecycle
    proof = package.read(PROOF)
    both = proof['live']
    package.require(len(both) == 2 and all(r['measured']['status'] == 'PASS' and
                    r['owned_pids_released'] and r['workers'] == both[0]['workers'] for r in both),
                    'Two completed, byte-bound outgoing calls required')
    previous = package.read(PUBLICATION)['publication']
    released = deployment/'build/service/manifest.json'
    package.require(package.sha(released) == previous['primary'] and
                    package.sha(build/'q4t-ingress') == package.read(released)['files']['bin/q4t-ingress'] and
                    proof['contract']['outbound_connected_seconds'] == DIAL['connected_timeout_seconds'],
                    'Qualified ingress or connected duration differs')
    selected = dict(profile='q4t-live-workers-v1', engine_sha256=package.sha(build/'q4t'),
                    files=both[0]['workers'])
    lifecycle.prepare_from_manifest(out, build, deployment, previous['primary'],
        history.TRANSCRIPTION_CREDENTIAL_REVIEWED, KEY, SOURCES, live_workers=selected, worker_directory=installed)
    carrier = out/'carrier'
    carrier.mkdir(mode=0o700)
    cert, key = carrier/'cert.pem', carrier/'key.pem'
    subprocess.run(['openssl','req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256',
                    '-nodes','-keyout',key,'-out',cert,'-subj','/CN=q4t-capacity-carrier',
                    '-addext','subjectAltName=IP:'+actor.ADDRESS,'-days','1'],
                   check=True, capture_output=True, timeout=15)
    for role, limit in actor.LIMIT.items():
        path = out/role/'plan.json'
        plan = package.read(path)
        plan[KEY].update(carrier_ca=package.sha(cert), carrier_key=package.sha(key),
                         preparation_netns=os.stat('/proc/self/ns/net').st_ino)
        plan['limits'][KEY] = limit
        package.save(path, plan)


def check_carrier(carrier, pins):
    package.require(os.stat('/proc/self/ns/net').st_ino != pins['preparation_netns'] and
                    [name for _, name in socket.if_nameindex()] == ['lo'] and
                    package.sha('/etc/ssl/certs/ca-certificates.crt') == package.sha(carrier/'cert.pem')
                        == pins['carrier_ca'] and package.sha(carrier/'key.pem') == pins['carrier_key'],
                    'Carrier qualification requires the isolated loopback and its private trust mount')


def business(stage):
    role = stage.plan['name']
    carrier = stage.out.parent/'carrier'
    previous = None if role == 'primary' else package.read(stage.out.parent/'primary'/actor.RECEIPT)
    owner = 'alpha' if role == 'primary' else 'beta'
    stage.same_model()
    row = actor.execute(stage.plan['public_port'], stage.plan['tls']['certificate'], stage.keys,
                        owner, carrier, lambda: stage.budget(KEY), stage.out/'sip-call-progress.jsonl', previous)
    package.save(stage.out/actor.RECEIPT, row)
    verify_call(row, owner, previous)
    stage.same_model()


def verify_call(row, owner, previous=None, *, recording=True, secure_ingress=True):
    session = row['session_id']
    require = package.require
    require(owner in actor.TONES and owner == row['owner'] and re.fullmatch(r'live_[a-f0-9]{32}',session),
            'Outgoing session or owner differs')
    other = 'beta' if owner == 'alpha' else 'alpha'
    path = '/v1/live/sessions/'+session
    upgrade = 'WSS' if secure_ingress else 'WS'
    expected = [(owner,'POST','/v1/live/sessions',201), (owner,upgrade,path+'/attach',101),
                (owner,'POST',path+'/hangup',200), (other,'GET',path+'/content',404),
                (owner,'GET',path+'/content',200 if recording else 404)]
    if not recording:
        require(row['recording'] is None and row.get('recording_denied') ==
                dict(code='live_recording_disabled', param='session.store'),
                'Disabled call must reject recording before dialing')
        expected.insert(0, (owner,'POST','/v1/live/sessions',403))
    restored = None
    if previous is not None:
        require(previous['owner'] == other and previous['session_id'] != session,
                'Distinct client calls required')
        prior_path = '/v1/live/sessions/'+previous['session_id']+'/content'
        expected[:0] = [(owner,'GET',prior_path,404), (other,'GET',prior_path,200 if recording else 404)]
        rec = previous['recording']
        if recording:
            restored = dict(session_id=previous['session_id'], sha256=rec['sha256'], size=rec['size'])
            require(row['recording']['sha256'] != rec['sha256'], 'Independent call audio required')
        else:
            require(rec is None, 'Prior call must share the disabled recording policy')
            restored = dict(session_id=previous['session_id'], owner_status=404)
    rows = row['requests']
    require([(r['client'],r['method'],r['path'],r['status']) for r in rows] == expected and
            row['previous'] == restored, 'Scoped requests or restored recording differ')
    ids = [r['request_id'] for r in rows if r['method'] != upgrade]
    require(len(set(ids)) == len(ids) and all(re.fullmatch(r'req-[a-f0-9]{32}', s) for s in ids),
            'Distinct HTTP receipts required')
    events = row['events']
    require([v['type'] for v in events] == ['transport.ringing','transport.answered'] and
            len({v['id'] for v in events}) == 2 and
            all(re.fullmatch(r'event_[a-f0-9]{32}',v['id']) for v in events) and
            row['carrier'] == ['INVITE','180','200','ACK','BYE','200'], 'Signaling sequence differs')
    incoming, outgoing = actor.TONES[owner]
    channels = [(row['received'],incoming),(row['sent'],outgoing)]
    if recording:
        rec = row['recording']
        require(re.fullmatch(r'[a-f0-9]{64}', rec['sha256']) and
                0 < rec['size'] == 44+4*rec['frames'] <= 2 << 20, 'Stereo WAV identity or extent')
        channels.extend(((rec['left'],incoming),(rec['right'],outgoing)))
    for channel, hz in channels:
        require(channel['hz'] == hz and channel['peak'] > 5000 and 0 <= channel['cross'] < 1600,
                'Incorrect audio direction or tone')


def verify(phase, plan, capabilities, current):
    name = plan['name']
    prior_path = phase/'previous-profile.json'
    before = profile_record.read(prior_path)
    change = plan[KEY]
    declared = dict(before['capabilities'], protocol_source_sha256=change['protocol'],
                    live=dict(before['capabilities']['live'], sip_outbound=DIAL, sip_inbound_trunks='configured_file'))
    package.require(package.sha(prior_path) == change['previous'] == history.TRANSCRIPTION_CREDENTIAL_REVIEWED[name]
                    and change['release'] == plan['selected_sha256'] == package.read(PUBLICATION)['publication']['primary']
                    and package.same_json(capabilities, declared) and plan['capacity'] == before['capacity']
                    and plan['live_workers']['files'] == package.read(PROOF)['live'][0]['workers']
                    and plan['limits'][KEY] == package.read(phase/'result.json')['counts'][KEY] == actor.LIMIT[name]
                    and all(package.sha(f) == plan['sources'][str(f.relative_to(ROOT))] for f in SOURCES),
                    'Outgoing profile differs from the reviewed source, workers, capacity or declaration')
    previous = None if name == 'primary' else package.read(phase.parent/'primary'/actor.RECEIPT)
    verify_call(package.read(phase/actor.RECEIPT), 'alpha' if name == 'primary' else 'beta', previous)
    inherited = before['business']['live']['evidence_sha256']
    package.require(history.TRANSCRIPTION_CREDENTIAL_RECEIPT in inherited, 'Missing issued credential profile')
    return {**{k:v for k,v in inherited.items() if k not in current}, actor.RECEIPT:package.sha(phase/actor.RECEIPT)}
