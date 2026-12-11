"""Read three previously measured Responses through an isolated registered engine and TLS ingress."""
import argparse
from contextlib import ExitStack
import gzip
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
sys.path.insert(0, str(PROJECT))
from tools.serve_grammar_reap.acceptance import child_subreaper, guard, verify_lease
from tools.serve_realtime.ingress_fixture import NativeIngress, certificate
from tools.serve_recovery import journal, profile_record, quota_control, usage_control
from tools.serve_service.package import read, require, save, sha


def copy_records(installation, directory):
    archives = installation / '.q4t-work/serve-responses-agents-20261123'
    shell = read(HERE.parent / 'serve-shell-history-20261126/business.json')
    mcp = read(HERE.parent / 'serve-mcp-error-sdk-20261127/business.json')
    ids = {'shell': shell['client']['response'], 'answer': shell['client']['follow'],
           'mcp': mcp['clients']['2.8.1']['id']}
    directory.mkdir(mode=0o700)
    fmt = archives / 'client-shell-business-01/objects/.q4t-format'
    require(sha(fmt) == shell['records']['.q4t-format'], 'Original object-store format differs')
    shutil.copyfile(fmt, directory / fmt.name)
    principal = hashlib.sha256(b'client:alpha').hexdigest()
    records = {}
    for name, rid in ids.items():
        filename = f'{principal}.response.{rid}.json'
        source = 'mcp-error-sdk-business-01' if name == 'mcp' else 'client-shell-business-01'
        path = archives / source / 'objects' / filename
        expected = mcp['original'] if name == 'mcp' else shell['records'][filename]
        require(sha(path) == expected, 'Stored input differs from original business record')
        record = read(path)['record']
        require(record['id'] == rid and record['owner'] == principal and
                record['expires_at'] > time.time(), 'Expired or unrelated stored response')
        shutil.copyfile(path, directory / filename)
        require(sha(directory / filename) == expected, 'Copied response differs')
        records[name] = dict(id=rid, sha256=expected, file=filename, expires_at=record['expires_at'])
    return ids, records


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(5)


def probe(installation, out):
    lease = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_lease(lease, guard.common_lock())
    os.umask(0o077)
    out.mkdir(mode=0o700)
    state = installation / 'build/service-native-state'
    public = read(HERE.parent / 'serve-video-software-codecs-20261211/issued.json')['publication']
    bundle = Path(read(state / 'service.json')['package'])
    engine, ingress = bundle / 'engine/q4t', bundle / 'bin/q4t-ingress'
    revision = read(state / 'service-publication/policy.json')['state']['policy']['revision']
    require(revision == public['publication_revision'] == 762 and
            sha(bundle / 'manifest.json') == public['primary'] and sha(engine) == public['engine'] and
            read(state / 'ledger.json')['state']['desired'] == 'STOPPED', 'Unexpected registered version')
    protected = ('ledger.json', 'service.json', 'service-publication/policy.json',
                 'version-selection/policy.json', 'profile-selection/policy.json',
                 'client-access/policy.json', 'client-limits/policy.json', 'client-usage/policy.json')
    before = {name: sha(state / name) for name in protected}
    ids, records = copy_records(installation, out / 'objects')
    deadline = time.monotonic() + 210
    identity = str(uuid.uuid4())
    credentials = {name: secrets.token_hex(32) for name in ('alpha', 'beta')}
    token = secrets.token_hex(32)
    policy = out / 'policy.json'
    clients = [dict(id=name, max_inflight=4, max_control_inflight=4, max_prompt_tokens=8192,
                    max_output_tokens=256, max_body_bytes=1 << 20,
                    requests_per_minute=60, tokens_per_minute=32000) for name in credentials]
    save(policy, dict(version=3, revision=1, fair_queue=True, gateway_token=token, clients=clients))
    tls = certificate(out / 'private-tls')
    context = ssl.create_default_context(cafile=tls['certificate'])
    with ExitStack() as reservations:
        sockets = [reservations.enter_context(socket.socket()) for _ in range(3)]
        for sock in sockets:
            sock.bind(('127.0.0.1', 0))
        backend, operations, front = (sock.getsockname()[1] for sock in sockets)
    profile = profile_record.read(bundle / 'profile-light.json')['capacity']
    require(profile['mtp_enabled'] is False and profile['host'] == '127.0.0.1', 'Unexpected light profile')
    model_dir = read(installation / '.q4t-work/serve-live-discovery-20261123/business-01/primary/plan.json')['model']
    args = [engine, 'serve', '--model-dir', model_dir, '--host', '127.0.0.1',
            '--port', str(backend), '--operations-port', str(operations), '--no-mtp',
            '--allow-media', '--object-store-dir', out / 'objects', '--client-policy-file', policy]
    for key in ('max_seq', 'max_len', 'max_prefill', 'max_tokens', 'max_inflight_requests',
                'max_queued_requests', 'startup_memory_headroom_mib'):
        args.extend(('--' + key.replace('_', '-'), str(profile[key])))
    bodies, replies = {}, {}
    with child_subreaper(), ExitStack() as owned:
        log = owned.enter_context((out / 'model.log').open('xb'))
        process = subprocess.Popen(args, stdout=log, stderr=log, pass_fds=(lease,), env=dict(os.environ,
            Q4T_SERVICE_ID=identity, Q4T_POLICY_PARENT_PID=str(os.getpid()),
            Q4T_POLICY_PARENT_START=str(journal.process_start(os.getpid())), Q4T_MODEL_GENERATION='1'))
        owned.callback(stop, process)
        channel = usage_control.Channel(quota_control.address(identity, 1))
        owned.callback(channel.close)
        ready_by = time.monotonic() + 145
        while time.monotonic() < ready_by:
            require(process.poll() is None, 'The isolated engine exited before readiness')
            conn = http.client.HTTPConnection('127.0.0.1', operations, timeout=1)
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
            time.sleep(.25)
        else:
            raise TimeoutError('Isolated engine readiness')
        gateway = NativeIngress(out / 'ingress', ingress, front, backend, operations,
                                token, credentials, tls, lambda: process.poll() is None)
        owned.callback(gateway.close)
        channel.request('usage_restore')
        for _ in range(300):
            if channel.step(process.pid, journal.process_start(process.pid))['applied']:
                break
            time.sleep(.02)
        else:
            raise TimeoutError('Restore the isolated fixture usage')

        def get(label, rid, query='', *, version='3.55.1', principal='alpha', expected=200):
            remaining = deadline - time.monotonic()
            require(remaining > 0 and len(replies) < 10, 'Probe budget exhausted')
            path = '/v1/responses/' + rid + query
            conn = http.client.HTTPSConnection('127.0.0.1', front, context=context, timeout=min(8, remaining))
            try:
                conn.request('GET', path, headers={'Authorization': 'Bearer ' + credentials[principal],
                    'X-Stainless-Lang': 'python', 'X-Stainless-Package-Version': version})
                result = conn.getresponse()
                body = result.read(2 ** 20 + 1)
                require(len(body) <= 2 ** 20, 'Probe body exceeded its bound')
                replies[label] = dict(path=path, method='GET', status=result.status, principal=principal,
                    client_version=version, media=result.getheader('Content-Type'), vary=result.getheader('Vary'),
                    bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
                bodies[label] = body.decode('utf-8')
                save(out / 'progress.json', replies)
                require(result.status == expected, f'{label} returned {result.status}')
            finally:
                conn.close()

        stream = '?stream=true&include_obfuscation=false'
        get('shell_full', ids['shell'], stream)
        get('shell_tail', ids['shell'], stream + '&starting_after=25')
        get('shell_resource', ids['shell'])
        get('shell_foreign', ids['shell'], stream, principal='beta', expected=404)
        get('mcp_full', ids['mcp'], stream)
        get('mcp_legacy', ids['mcp'], stream, version='2.8.1')
        get('mcp_tail', ids['mcp'], stream + '&starting_after=4')
        get('mcp_resource', ids['mcp'])
        get('mcp_foreign', ids['mcp'], stream, principal='beta', expected=404)
        get('answer', ids['answer'])
    for port in (backend, operations, front):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(('127.0.0.1', port))
    require(process.poll() is not None and gateway.process.poll() is not None and
            before == {name: sha(state / name) for name in protected}, 'Cleanup or registered state differs')
    require(all(sha(out / 'objects' / r['file']) == r['sha256'] for r in records.values()),
            'Reading changed the copied source records')
    archive = out / 'http.json.gz'
    archive.write_bytes(gzip.compress(json.dumps(bodies, ensure_ascii=False).encode(), mtime=0))
    save(out / 'device.json', dict(revision=revision, engine_sha256=public['engine'],
         primary_manifest_sha256=public['primary'], ingress_sha256=sha(ingress), records=records,
         protected=before, http=replies, http_archive_sha256=sha(archive), registered_intent='STOPPED',
         model_starts=1, generations=0, tool_executions=0, all_ports_released=True))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--installation', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    probe(args.installation.resolve(), args.output.resolve())
