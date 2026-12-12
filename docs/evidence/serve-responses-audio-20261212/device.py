"""Run one unregistered candidate in the project's strict lease and private state."""
import argparse
from contextlib import ExitStack
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import subprocess
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from business import run
from tools.evalscope import gpu_exclusive
from tools.serve_realtime.ingress_fixture import NativeIngress, certificate
from tools.serve_recovery import journal, quota_control, usage_control
from tools.serve_recovery.child import verify_lease
from tools.serve_service import package


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def observe(host):
    state = host/'build/service-native-state'
    return dict(desired=read(state/'ledger.json')['state']['desired'],
                publication=read(state/'service-publication/policy.json')['state']['policy']['revision'],
                hashes={name: sha(host/name) for name in (
                    'build/q4t', 'build/q4t.release.json', 'build/service.release.json',
                    'build/service/manifest.json','build/service-native-state/ledger.json',
                    'build/service-native-state/service-publication/policy.json')})


def reserve_ports():
    with ExitStack() as group:
        ports = []
        for _ in range(3):
            sock = group.enter_context(socket.socket())
            sock.bind(('127.0.0.1', 0))
            ports.append(sock.getsockname()[1])
        return ports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('engine', 'bundle', 'host', 'sdks', 'out'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *args: sys.exit(124))
    os.umask(0o077)
    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_lease(fd, gpu_exclusive.common_lock())
    out = args.out
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    def save(name, value):
        (out/name).write_text(json.dumps(value, indent=2)+'\n')
    before = observe(args.host)
    assert before['desired'] == 'STOPPED'
    bundle = args.bundle
    core = bundle/'engine'
    manifest = read(core/'manifest.json')
    meta = read(bundle/'manifest.json')
    manifest['settings']['profile'] = meta['recovery_profiles']['profiles']['primary']
    engine = args.engine.resolve()
    assert sha(engine) != sha(core/'q4t')
    declared = read(engine.parent/'generated/q4t/server/chat_protocol_sources.json')
    assert all(sha(ROOT/file) == value for file, value in declared.items())
    protocol = re.search(r'kProtocol\[\] = "([a-f0-9]{64})"',
                         (engine.parent/'generated/q4t/server/chat_protocol_identity.h').read_text())[1]
    port, op, front = reserve_ports()
    tls = certificate(out/'tls')
    keys = {k: secrets.token_hex(32) for k in ('alpha','beta')}
    token = secrets.token_hex(32)
    clients = [dict(c, requests_per_minute=60, tokens_per_minute=32000)
               for c in read(core/'client-policy.json')['clients'] if c['id'] in keys]
    assert len(clients)==2
    policy = out/'policy.json'
    save(policy.name, dict(version=3,revision=0,fair_queue=True,gateway_token=token,clients=clients))
    state = out/'state'
    state.mkdir(mode=0o700)
    cmd = package.command(core, manifest, state_directory=state)
    assert cmd[0] == str(core/'q4t')
    cmd[0] = str(engine)
    for flag, value in {'--port':port,'--operations-port':op,'--client-policy-file':policy,
                        '--object-store-dir':out/'objects'}.items():
        assert cmd.count(flag)==1
        cmd[cmd.index(flag)+1] = str(value)
    identity = str(uuid.uuid4())
    env = dict(os.environ, Q4T_SERVICE_ID=identity,Q4T_POLICY_PARENT_PID=str(os.getpid()),
               Q4T_POLICY_PARENT_START=str(journal.process_start(os.getpid())),Q4T_MODEL_GENERATION='1')
    ch = usage_control.Channel(quota_control.address(identity,1))
    proc = gateway = None
    report = dict(before=before,engine=sha(engine),protocol=protocol,
                  protocol_sources=len(declared),base_manifest=sha(bundle/'manifest.json'),
                  status='INCOMPLETE',starts=0)
    def get(path):
        conn = HTTPConnection('127.0.0.1',op,timeout=2)
        try:
            conn.request('GET',path)
            reply=conn.getresponse()
            return reply.status,reply.read(3*1024*1024)
        finally:
            conn.close()
    try:
        with (out/'model.log').open('xb') as log:
            proc=subprocess.Popen(cmd,cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=log,
                                  env=env,pass_fds=(fd,))
        report.update(starts=1,pid=proc.pid)
        for _ in range(1100):
            if proc.poll() is not None:raise RuntimeError('Candidate exited before readiness')
            try:
                if get('/readyz')[0]==200:break
            except OSError:pass
            time.sleep(.2)
        else:raise TimeoutError('Candidate readiness')
        assert sha(Path('/proc')/str(proc.pid)/'exe')==report['engine']
        status,raw = get('/v1/config')
        assert status==200 and json.loads(raw)['protocol_source_sha256']==protocol
        report['configuration_sha256']=hashlib.sha256(raw).hexdigest()
        ch.request('usage_restore')
        for _ in range(350):
            if ch.step(proc.pid,journal.process_start(proc.pid))['applied']:break
            time.sleep(.02)
        else:raise TimeoutError('Usage restore')
        gateway=NativeIngress(out/'ingress',bundle/'bin/q4t-ingress',front,port,op,token,
                              keys,tls,lambda:proc.poll() is None)
        report['business']=run(front,tls['certificate'],keys,read(args.sdks),out)
        assert get('/readyz')[0]==200
        report['status']='PASSED'
    finally:
        try:
            ch.close()
            if gateway:gateway.close()
        finally:
            if proc and proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=35)
                except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=8)
            for file in (policy,Path(tls['key']),out/'ingress/ingress.json'):
                file.unlink(missing_ok=True)
            report['exit_code']=proc.returncode if proc else None
            with ExitStack() as group:
                for p in (front,port,op):
                    sock=group.enter_context(socket.socket())
                    sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                    sock.bind(('127.0.0.1',p))
            report.update(ports_free=True,after=observe(args.host))
            save('execution.json',report)
    assert report['after']==before and report['exit_code']==0
if __name__=='__main__':
    main()
