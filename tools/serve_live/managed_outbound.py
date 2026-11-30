"""Exercise the shipped loopback ingress and the deployment's recording policy."""
from pathlib import Path
import re

from tools.serve_live import outbound_handoff as call, outbound_profiles as profiles
from tools.serve_recovery import profile_live_reuse, profile_record
from tools.serve_service import package


def stored_metadata(directory, session, recording):
    package.require(re.fullmatch(r'live_[0-9a-f]{32}', session), 'Invalid call identity')
    rows = list(directory.glob('*.live_recording.'+session+'.json'))
    package.require(len(rows) == int(recording), 'Stored audio metadata differs from deployment permission')
    return package.sha(rows[0]) if rows else None


def check(out, mode, profile, recording):
    package.require(mode in ('prepare','restore') and type(recording) is bool, 'Invalid managed observation')
    owner = 'alpha' if mode == 'prepare' else 'beta'
    prior = None if mode == 'prepare' else package.read(out/'prepare-call.json')
    row = package.read(out/(mode+'-call.json'))
    profiles.verify_call(row, owner, prior, recording=recording, secure_ingress=False)
    proof = package.read(out/(mode+'-runtime.json'))
    package.require(proof['recording_enabled'] is recording and proof['model_pid'] > 0 and
                    proof['model_binary_sha256'] == profile['identity']['binary_sha256'] and
                    proof['worker_files'] == profile['business']['live']['workers']['files'] and
                    proof['profile_sha256'] == profile_live_reuse.record_hash(profile) ==
                    profile_live_reuse.OUTBOUND_SIP_REVIEWED['primary'], 'Managed model and workers differ')
    objects = out/'state/application-objects'
    package.require(proof['stored_metadata'] == stored_metadata(objects, row['session_id'], recording),
                    'Stored recording metadata changed')
    if prior is not None:
        initial = package.read(out/'prepare-runtime.json')
        package.require(initial['model_pid'] != proof['model_pid'] and
                        initial['stored_metadata'] == stored_metadata(objects, prior['session_id'], recording),
                        'Prior recording or model replacement differs')
    return dict(session=row['session_id'], owner=owner, stored_metadata=proof['stored_metadata'],
                previous=row['previous'], recording=recording, receipt_sha256=package.sha(out/(mode+'-call.json')),
                runtime_sha256=package.sha(out/(mode+'-runtime.json')),
                traces=[r['request_id'] for r in row['requests'] if r['method'] != 'WS'])


def execute(policy, out, port, mode, engine, model_pid, carrier, carrier_pins, recording, previous=None):
    package.require(mode in ('prepare','restore') and (previous is None) == (mode == 'prepare')
                    and policy['listen_host'] == '127.0.0.1' and policy['listen_port'] == port,
                    'Expected the private managed ingress')
    profiles.check_carrier(carrier, carrier_pins)
    profile = profile_record.read(engine.parents[1]/'profile-primary.json')
    manifest = package.read(engine.parent/'manifest.json')
    objects = out/'state/application-objects'
    proc = Path('/proc')/str(model_pid)
    argv = (proc/'cmdline').read_bytes().decode().rstrip('\0').split('\0')
    binary = package.sha(proc/'exe')
    selection = manifest['live_workers']['files']
    package.require(binary == package.sha(engine) == manifest['files']['q4t'] and
                    profile['identity']['binary_sha256'] == binary and
                    manifest['settings']['application_state'].get('live_recordings', False) is recording and
                    argv.count('--live-recordings') == int(recording) and
                    Path(argv[argv.index('--object-store-dir')+1]) == objects and
                    Path(argv[argv.index('--client-policy-file')+1]).is_relative_to(out/'state/runs') and
                    argv[argv.index('--live-worker-sha256')+1].split(',') ==
                    [selection[n] for n in package.LIVE_WORKERS], 'Shipped model, recording policy or media argv differs')
    if previous is not None:
        package.require(previous == check(out,'prepare',profile,recording), 'Previous call receipt differs')
    count = 0
    limit = (5 if mode == 'prepare' else 7) + int(not recording)
    def budget():
        nonlocal count
        count += 1
        package.require(count <= limit, 'Managed outgoing request bound exceeded')
    prior = None if previous is None else package.read(out/'prepare-call.json')
    keys = {client['id']:client['api_key'] for client in policy['clients']}
    owner = 'alpha' if mode == 'prepare' else 'beta'
    row = call.execute(port,None,keys,owner,carrier,budget,out/(mode+'-progress.jsonl'),prior,recording=recording)
    package.require(count == limit, 'Incomplete outgoing call')
    package.save(out/(mode+'-call.json'), row)
    package.save(out/(mode+'-runtime.json'), dict(model_pid=model_pid, model_binary_sha256=binary,
                 worker_files=selection, profile_sha256=profile_live_reuse.record_hash(profile),
                 recording_enabled=recording, stored_metadata=stored_metadata(objects, row['session_id'], recording)))
    result = check(out,mode,profile,recording)
    package.save(out/(mode+'-run.json'),result)
    return result
