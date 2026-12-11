"""Exercise mixed assistant history with one isolated candidate and the registered TLS ingress."""
import argparse
from contextlib import ExitStack
import gzip
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_grammar_reap.acceptance import child_subreaper, guard, verify_lease
from tools.serve_realtime.ingress_fixture import NativeIngress, certificate
from tools.serve_recovery import journal, profile_record, quota_control, usage_control
from tools.serve_service.package import read, require, save, sha


def stop(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(15)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(5)


def run(args):
    lease = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_lease(lease, guard.common_lock())
    state = args.installation.resolve() / 'build/service-native-state'
    policy = state / 'service-publication/policy.json'
    revision = read(policy)['state']['policy']['revision']
    require(revision == 762 and read(state / 'ledger.json')['state']['desired'] == 'STOPPED',
            'Unexpected registered release or intent')
    bundle = Path(read(state / 'service.json')['package'])
    issued = read(HERE.parent / 'serve-video-software-codecs-20261211/issued.json')['publication']
    require(sha(bundle / 'manifest.json') == issued['primary'], 'Registered bundle differs')
    profile = profile_record.read(bundle / 'profile-light.json')['capacity']
    require(profile['mtp_enabled'] is False, 'Expected a light profile')
    paths = ['ledger.json', 'service.json', 'service-publication/policy.json', 'version-selection/policy.json',
             'profile-selection/policy.json', 'client-access/policy.json', 'client-limits/policy.json',
             'client-usage/policy.json']
    before = {p: sha(state / p) for p in paths}
    out = args.output.resolve()
    os.umask(0o077)
    out.mkdir(mode=0o700)
    (out / 'objects').mkdir(mode=0o700)
    keys = {key: secrets.token_hex(32) for key in ('alpha', 'beta')}
    token = secrets.token_hex(32)
    identity = str(uuid.uuid4())
    clients = [dict(id=key, max_inflight=4, max_control_inflight=4, max_prompt_tokens=8192,
                    max_output_tokens=256, max_body_bytes=1048576,
                    requests_per_minute=60, tokens_per_minute=32000) for key in keys]
    fixture_policy = out / 'private-policy.json'
    save(fixture_policy, dict(version=3, revision=1, fair_queue=True, gateway_token=token, clients=clients))
    tls = certificate(out / 'tls')
    with ExitStack() as ports:
        sockets = [ports.enter_context(socket.socket()) for _ in range(3)]
        for sock in sockets:
            sock.bind(('127.0.0.1', 0))
        backend, ops, front = [sock.getsockname()[1] for sock in sockets]
    engine = args.engine.resolve()
    ingress = bundle / 'bin/q4t-ingress'
    model = read(args.installation / '.q4t-work/serve-live-discovery-20261123/business-01/primary/plan.json')['model']
    cmd = [engine, 'serve', '--model-dir', model, '--host', '127.0.0.1', '--port', str(backend),
           '--operations-port', str(ops), '--no-mtp', '--allow-media', '--object-store-dir', out / 'objects',
           '--client-policy-file', fixture_policy]
    for field in ('max_seq', 'max_len', 'max_prefill', 'max_tokens', 'max_inflight_requests',
                  'max_queued_requests', 'startup_memory_headroom_mib'):
        cmd.extend(('--' + field.replace('_', '-'), str(profile[field])))
    sdk = read(args.sdk_plan)
    with child_subreaper(), ExitStack() as owned:
        log = owned.enter_context((out / 'model.log').open('xb'))
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, pass_fds=(lease,),
            env=dict(os.environ, Q4T_SERVICE_ID=identity, Q4T_POLICY_PARENT_PID=str(os.getpid()),
                     Q4T_POLICY_PARENT_START=str(journal.process_start(os.getpid())), Q4T_MODEL_GENERATION='1'))
        owned.callback(stop, proc)
        channel = usage_control.Channel(quota_control.address(identity, 1))
        owned.callback(channel.close)
        end = time.monotonic() + 160
        while time.monotonic() < end:
            require(proc.poll() is None, 'Isolated candidate exited before readiness')
            conn = http.client.HTTPConnection('127.0.0.1', ops, timeout=1)
            try:
                conn.request('GET', '/readyz')
                response = conn.getresponse()
                response.read()
                if response.status == 200:
                    break
            except OSError:
                pass
            finally:
                conn.close()
            time.sleep(.2)
        else:
            raise TimeoutError('Isolated candidate readiness')
        gateway = NativeIngress(out / 'ingress', ingress, front, backend, ops, token, keys, tls,
                                lambda: proc.poll() is None)
        owned.callback(gateway.close)
        channel.request('usage_restore')
        for _ in range(300):
            if channel.step(proc.pid, journal.process_start(proc.pid))['applied']:
                break
            time.sleep(.02)
        else:
            raise TimeoutError('Restore isolated quota control')
        cfg = dict(base=f'https://127.0.0.1:{front}/v1', policy=str(policy), keys=keys,
                   sdk=sdk['sdks']['node-7.47.0'], wire=str(out / 'wire.json'))
        business = subprocess.run([sdk['node'], HERE / 'business.mjs'], input=json.dumps(cfg),
            env=dict(os.environ, NODE_EXTRA_CA_CERTS=tls['certificate']), text=True, timeout=125,
            capture_output=True)
        (out / 'business.log').write_text(business.stderr)
    for port in (backend, ops, front):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(('127.0.0.1', port))
    require(proc.poll() is not None and gateway.process.poll() is not None and
            before == {p: sha(state / p) for p in paths}, 'Candidate cleanup or registered state differs')
    require(business.returncode == 0, 'Official SDK business failed; see private business.log')
    archive = out / 'http.json.gz'
    archive.write_bytes(gzip.compress((out / 'wire.json').read_bytes(), mtime=0))
    save(out / 'device.json', dict(registered_revision=revision, registered_intent='STOPPED',
        protected=before, engine_sha256=sha(engine), ingress_sha256=sha(ingress), starts=1,
        manifest_sha256=issued['primary'], ports_released=True, http_sha256=sha(archive),
        business=json.loads(business.stdout)))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    for option in ('installation', 'output', 'engine', 'sdk-plan'):
        ap.add_argument('--' + option, type=Path, required=True)
    run(ap.parse_args())
