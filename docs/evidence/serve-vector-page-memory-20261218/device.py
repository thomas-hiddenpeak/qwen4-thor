"""Run the vector page budget check in a private Thor group and inherited lease."""
import argparse
from contextlib import ExitStack, closing
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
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
    assert out.is_relative_to(repo/'.q4t-work'/'serve-vector-page-memory-20261218')
    assert os.statvfs(out.parent).f_bavail * os.statvfs(out.parent).f_frsize > 2**30
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    build=args.host.resolve()/'build'
    bundle=(build/'service').resolve(strict=True)
    core=bundle/'engine'
    assert out.parent.name=='after' and out.name=='http'
    compare=read(stage/'native.json')
    candidate=stage/'q4t'
    assert digest(candidate)==compare['engine']
    pub=read(args.issued)['publication']
    verify_registration(build,pub,stopped_handoff=True)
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
    assert len(before)==pub['protected_files']
    port,ops,front=free_ports(3)
    tls=certificate(out/'tls')
    keys={name:secrets.token_hex(32) for name in ('alpha','beta')}
    token=secrets.token_hex(32)
    clients=[dict(c,max_body_bytes=8*1024**2,requests_per_minute=60,tokens_per_minute=32000)
             for c in read(core/'client-policy.json')['clients'] if c['id'] in keys]
    assert len(clients)==len(keys)
    # Separate private test corpus created through real C++ writes, with
    # no active worker. Never use the installed application's object store.
    import shutil
    def snapshots(path):
        return {x.name:digest(x) for x in path.glob('*.json') if x.is_file() and not x.is_symlink()}
    objects=out/'objects'
    seeds=snapshots(stage/'stable')
    assert len(seeds)==66
    objects.mkdir(mode=0o700)
    for name in [*seeds,'.q4t-format']:
        shutil.copyfile(stage/'stable'/name,objects/name,follow_symlinks=False)
    assert seeds==snapshots(objects)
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
    workers=manifest['live_workers']['files']
    assert {k:digest(candidate.with_name(k)) for k in package.LIVE_WORKERS}==workers
    assert cmd.count('--live-worker-sha256')==1
    cmd[cmd.index('--live-worker-sha256')+1]=','.join(workers[k] for k in package.LIVE_WORKERS)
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
    result=dict(status='INCOMPLETE',worker_sha256=workers,manifest=pub['primary'],engine=compare['engine'],registered_engine=pub['engine'],starts=0,
                registered_revision=pub['publication_revision'],protected=before)
    import signal
    def stop(*args):raise TimeoutError('Bounded model check exceeded its deadline')
    signal.signal(signal.SIGALRM,stop)
    signal.alarm(300)
    try:
        with (out/'model.log').open('xb') as log:
            proc=subprocess.Popen(cmd,cwd=repo,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,pass_fds=(fd,))
        result.update(starts=1,pid=proc.pid)
        deadline=time.monotonic()+230
        while time.monotonic()<deadline:
            assert proc.poll() is None,'Test program exited before readiness'
            try:
                if get('/readyz')[0]==200: break
            except OSError:
                pass
            time.sleep(.25)
        else:raise TimeoutError('Test program readiness')
        assert digest(Path('/proc',str(proc.pid),'exe'))==compare['engine']
        status,raw=get('/v1/config')
        assert status==200
        cfg=json.loads(raw);result['protocol']=cfg['protocol_source_sha256']
        assert result['protocol']==compare['protocol']
        channel.request('usage_restore')
        for _ in range(400):
            if channel.step(proc.pid,journal.process_start(proc.pid))['applied']:break
            time.sleep(.02)
        else:raise TimeoutError('Private quota restore')
        ingress=bundle/'bin/q4t-ingress'
        assert digest(ingress)==actual['files']['bin/q4t-ingress']
        ingress=stage/'q4t-ingress'
        assert digest(ingress)==read(stage/'ingress.json')['binary']
        result['ingress']=digest(ingress)
        gateway=NativeIngress(out/'ingress',ingress,front,port,ops,token,keys,tls,lambda:proc.poll() is None,body_bytes=8*1024**2,http_policy={'request_timeout_seconds':90})
        result['business']=run(front,tls['certificate'],keys,cfg['model'],out,get,proc,gateway.process,args.leaf,args.limitfd)
        assert get('/readyz')[0]==200
        final=snapshots(objects)
        assert all(final.get(k)==v for k,v in seeds.items())
        result['read_only_records']=len(seeds)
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
    verify_registration(build,pub,stopped_handoff=True)
    assert result['protected_unchanged'] and result['model_exit']==0


if __name__=='__main__':
    import pwd, traceback
    os.umask(0o077)
    stage=Path(__file__).resolve().parent
    repo=stage.parents[1]
    sys.path[:0]=[str(repo),str(stage)]
    from tools.serve_recovery import resource_kernel as kernel
    from tools.serve_startup_memory.native_pool_stage import receive_device_lease, verify_device_lease
    output=Path(sys.argv[1]).resolve()
    if len(sys.argv)==2:
        assert not output.exists()
        lease=int(os.environ['Q4T_MANAGED_LEASE_FD'])
        verify_device_lease(lease)
        domain=str(uuid.uuid4())
        sender,receiver=socket.socketpair(socket.AF_UNIX,socket.SOCK_DGRAM)
        with sender,receiver:
            socket.send_fds(sender,[b'L'],[lease])
            child=subprocess.run(['sudo','-n','/usr/bin/python3','-IB',__file__,str(output),domain],stdin=receiver)
        verify_device_lease(lease)
        assert not (kernel.CGROUP/('q4t-resource-'+domain)).exists()
        save(output.parent/'cleanup.json',dict(domain=domain,removed=True,child=child.returncode))
        child.check_returncode()
    else:
        uid,gid=int(os.environ['SUDO_UID']),int(os.environ['SUDO_GID'])
        assert os.geteuid()==0 and uid>0 and gid>0
        user=pwd.getpwuid(uid)
        record=kernel.create(str(uuid.uuid4()),sys.argv[2],uid,kernel.policy(20480,24576,512))
        root=Path(record['root'])
        try:
            with kernel.Scope(record) as scope:
                service=scope.fds['service']
                pid=os.fork()
                if not pid:
                    try:
                        enter=scope.join_descriptor('outer')
                        scope.join_self('outer',enter)
                        os.close(enter)
                        # Only the test controller can update this isolated, temporary leaf.
                        limitfd=os.open('memory.high',os.O_WRONLY|os.O_CLOEXEC|os.O_NOFOLLOW,dir_fd=service)
                        os.initgroups(user.pw_name,gid)
                        os.setresgid(gid,gid,gid)
                        os.setresuid(uid,uid,uid)
                        os.environ.update(HOME=user.pw_dir,USER=user.pw_name,LOGNAME=user.pw_name)
                        lease=receive_device_lease()
                        os.environ['Q4T_MANAGED_LEASE_FD']=str(lease)
                        join=scope.join_descriptor('service')
                        scope.join_self('service',join)
                        os.close(join)
                        save(output.parent/'domain.json',record)
                        main(argparse.Namespace(repo=repo,host=Path('/home/rm01/models/dev/qwen4-thor'),
                             output=output,issued=repo/'docs/evidence/serve-combined-delivery-20261217/issued.json',
                             leaf=root/'service',limitfd=limitfd))
                        verify_device_lease(lease)
                        os.close(limitfd)
                        os.close(lease)
                        os._exit(0)
                    except BaseException:
                        traceback.print_exc()
                        os._exit(1)
                _,status=os.waitpid(pid,0)
                kernel.write(service,'memory.high',20480*1024**2)
                assert os.waitstatus_to_exitcode(status)==0
        finally:
            with kernel.Scope(record) as scope:
                assert all(scope.empty(role) for role in kernel.NAMES)
                for role in kernel.NAMES:(root/role).rmdir()
            root.rmdir()
