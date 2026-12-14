"""Run the scoped history candidate without modifying the registered deployment."""
import argparse
from contextlib import ExitStack, closing
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import time
import uuid


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source,'sha256').hexdigest()


def save(path, data):
    with path.open('x') as output:
        json.dump(data,output,indent=2)
        output.write('\n')


def free_ports(count):
    with ExitStack() as group:
        sockets=[group.enter_context(socket.socket()) for _ in range(count)]
        for sock in sockets:
            sock.bind(('127.0.0.1',0))
        return [sock.getsockname()[1] for sock in sockets]


def main(args):
    repo=args.repo.resolve()
    sys.path[:0]=[str(Path(__file__).resolve().parent),str(repo)]
    from business import run
    from tools.evalscope import gpu_exclusive
    from tools.serve_realtime.ingress_fixture import NativeIngress, certificate
    from tools.serve_recovery import journal, quota_control, usage_control
    from tools.serve_recovery.child import verify_lease
    from tools.serve_service import package
    from tools.serve_audit.refresh_release_handoff import verify_registration

    fd=int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_lease(fd,gpu_exclusive.common_lock())
    out=args.output.resolve()
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    build=args.host.resolve()/'build'
    bundle=(build/'service').resolve(strict=True)
    core=bundle/'engine'
    compare=read(Path(__file__).resolve().parent/'native-build.json')
    candidate=repo/'build/serve-history-alias-projection-20261214/q4t'
    assert digest(candidate)==compare['candidate']
    pub=read(args.issued)['publication']
    assert pub['publication_revision']==782 and pub['engine']==compare['registered_782']
    assert pub['engine']!=compare['candidate']
    verify_registration(build,pub)
    assert pub['desired']=='STOPPED' and pub['primary']==digest(bundle/'manifest.json')
    assert pub['engine']==digest(build/'q4t')==digest(core/'q4t')
    manifest=read(core/'manifest.json')
    actual=read(bundle/'manifest.json')
    manifest['settings']['profile']=actual['recovery_profiles']['profiles']['primary']
    state=build/'service-native-state'
    def protected():
        db=read(state/'ledger.json')['state']
        assert db['desired']=='STOPPED' and not any(db['active'].values())
        return {str(p.relative_to(build)):digest(p) for p in state.rglob('*') if p.is_file() and
                (p==state/'ledger.json' or p.relative_to(state).parts[0].startswith(('client-','outer-recovery')))}
    before=protected()
    assert len(before)==pub['protected_files']==13
    port,ops,front=free_ports(3)
    tls=certificate(out/'tls')
    keys={name:secrets.token_hex(32) for name in ('alpha','beta')}
    token=secrets.token_hex(32)
    clients=[dict(c,requests_per_minute=60,tokens_per_minute=32000)
             for c in read(core/'client-policy.json')['clients'] if c['id'] in keys]
    assert len(clients)==len(keys)
    policy=out/'client-policy.json'
    save(policy,dict(version=3,revision=0,fair_queue=True,gateway_token=token,clients=clients))
    isolated=out/'state'
    isolated.mkdir(mode=0o700)
    cmd=package.command(core,manifest,state_directory=isolated)
    assert cmd[0]==str(core/'q4t')
    cmd[0]=str(candidate)
    for flag,value in {'--port':port,'--operations-port':ops,'--client-policy-file':policy,'--object-store-dir':out/'objects'}.items():
        assert cmd.count(flag)==1
        cmd[cmd.index(flag)+1]=str(value)
    identity=str(uuid.uuid4())
    env=dict(os.environ,Q4T_SERVICE_ID=identity,Q4T_MODEL_GENERATION='1',Q4T_POLICY_PARENT_PID=str(os.getpid()),
             Q4T_POLICY_PARENT_START=str(journal.process_start(os.getpid())))
    channel=usage_control.Channel(quota_control.address(identity,1))
    def get(path):
        with closing(HTTPConnection('127.0.0.1',ops,timeout=3)) as conn:
            conn.request('GET',path)
            resp=conn.getresponse()
            return resp.status,resp.read(3<<20)
    proc=gateway=None
    def expired(*_):
        raise TimeoutError("History validation exceeded its device window")
    signal.signal(signal.SIGALRM,expired)
    signal.alarm(510)
    result=dict(status='INCOMPLETE',manifest=pub['primary'],engine=compare['candidate'],registered_engine=pub['engine'],starts=0,
                registered_revision=pub['publication_revision'],protected=before)
    try:
        with (out/'model.log').open('xb') as log:
            proc=subprocess.Popen(cmd,cwd=repo,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,pass_fds=(fd,))
        result.update(starts=1,pid=proc.pid)
        deadline=time.monotonic()+230
        while time.monotonic()<deadline:
            assert proc.poll() is None,'Registered program exited before readiness'
            try:
                if get('/readyz')[0]==200: break
            except OSError:
                pass
            time.sleep(.25)
        else:raise TimeoutError('Registered program readiness')
        assert digest(Path('/proc',str(proc.pid),'exe'))==compare['candidate']
        status,raw=get('/v1/config')
        assert status==200
        cfg=json.loads(raw);result['protocol']=cfg['protocol_source_sha256']
        assert result['protocol']==compare['protocol']
        channel.request('usage_restore')
        for _ in range(400):
            if channel.step(proc.pid,journal.process_start(proc.pid))['applied']:break
            time.sleep(.02)
        else:raise TimeoutError('Private quota restore')
        gateway=NativeIngress(out/'ingress',bundle/'bin/q4t-ingress',front,port,ops,token,keys,tls,lambda:proc.poll() is None)
        result['business']=run(front,tls['certificate'],keys,cfg['model'],args.issued,out)
        assert get('/readyz')[0]==200
        result['status']='PASS'
    finally:
        signal.alarm(0)
        try:
            channel.close()
        finally:
            try:
                if gateway:gateway.close()
            finally:
                if proc and proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=35)
                    except subprocess.TimeoutExpired:
                        proc.kill();proc.wait(timeout=8)
                for secret in [policy,Path(tls['key']),out/'ingress/ingress.json']:
                    secret.unlink(missing_ok=True)
                with ExitStack() as group:
                    for port_number in (port,ops,front):
                        sock=group.enter_context(socket.socket())
                        sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                        sock.bind(('127.0.0.1',port_number))
                result.update(model_exit=proc.returncode if proc else None,ports_free=True,
                              protected_unchanged=(protected()==before))
                save(out/'result.json',result)
    verify_registration(build,pub)
    assert result['protected_unchanged'] and result['model_exit']==0


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('repo','host','issued','output'):
        parser.add_argument('--'+arg,type=Path,required=True)
    os.umask(0o077)
    main(parser.parse_args())
