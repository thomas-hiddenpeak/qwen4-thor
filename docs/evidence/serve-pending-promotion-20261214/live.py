"""Bounded real pending-promotion restart. Only a disposable service uses this journal."""
from contextlib import ExitStack
import hashlib
import json
import mmap
import os
from pathlib import Path
import resource
import socket
import subprocess
import sys
import time
import uuid

os.umask(0o077)
stage = Path(__file__).resolve().parent
repo = stage.parents[1]
sys.path.insert(0, str(repo))
from tools.evalscope import gpu_exclusive as gpu
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.examples.chat_client import ChatClient
from tools.release.release import child_subreaper
from tools.serve_recovery import access_store, child, control, ledger, profile_memory
from tools.serve_recovery import profile_policy, profile_store
from tools.serve_service import memory

def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    with path.open('x') as f:
        json.dump(data, f, indent=2)
        f.write('\n')


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


plan = read(stage/'plan.json')
pkg = Path(plan['package'])
state = pkg.parent/'state'
sid = read(state/'service.json')['service_id']
gateway = read(pkg/'gateway-policy.json')
limits = plan['limits']
required = plan['required']
audit = stage/'live'
lease = Path(plan['lease'])
MIB = 1 << 20


def policy():
    return profile_policy.validate(read(state/'profile-selection/policy.json')['state']['policy'])


def stopped(generation):
    value = read(state/'ledger.json')['state']
    assert value['desired'] == 'STOPPED' and not any(value['active'].values())
    assert value['generations']['model'] == generation and value['quarantine'] is None
    for key in ('listen_port', 'upstream_port', 'upstream_operations_port'):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(('127.0.0.1', gateway[key]))
    return value['generations']


def select_light(stack, data):
    # Touch private pages only until the actual available memory is in the window.
    # No meminfo substitution, cgroup/policy change or kernel cache flush.
    size = limits['chunk_mib'] * MIB
    while True:
        free = memory.read()['available_bytes']
        data['free'].append(free)
        assert free >= limits['floor_mib']*MIB
        if free <= limits['target_mib']*MIB:
            return
        assert data['held'] + size <= limits['max_hold_mib']*MIB
        block = stack.enter_context(mmap.mmap(-1, size, flags=mmap.MAP_ANONYMOUS | mmap.MAP_PRIVATE))
        block[::4096] = b'\1' * (size//4096)
        data['held'] += size
        time.sleep(.01)


def prepare_interrupted():
    # Inject only a durable promotion in the stopped disposable test journal.
    # Charge the real switch budget. Never edit a generation or forge a receipt.
    previous = policy()
    assert previous['selected']=='light' and previous['pending'] is None
    registry = read(pkg/'manifest.json')['recovery_profiles']
    detector = profile_memory.Detector(registry, plan['policy'])
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    target = 'primary'
    samples = []
    end = time.monotonic() + 77
    while time.monotonic() < end:
        sample = dict(memory.read(), sampled_monotonic=time.monotonic(), state='OPEN')
        samples.append(sample)
        stamp = ledger.Stamp(boot, time.monotonic_ns())
        result = detector.assess('light', sample, stamp.monotonic_ns)
        if (result and result['target'] == target and
                profile_policy.permission(previous,target,stamp)['allowed']):
            break
        time.sleep(.5)
    else:
        raise TimeoutError('promotion fixture not eligible')
    uid = str(uuid.uuid4())
    candidate = profile_policy.prepare(previous, target, result['reason'], uid, 1, stamp)
    with profile_store.open_bound(access_store.binding(state,sid)) as writer:
        receipt = writer.transact(uid, previous['revision'], candidate)
    assert receipt['durable'] and policy()==candidate and candidate['history'][:-1]==previous['history']
    write(audit/'intent.json',dict(samples=samples,receipt=receipt,policy=candidate))
    print('committed',uid,flush=True)
    return candidate


def chat(name, streaming):
    body = dict(model='qwen3.8-flash-next',messages=[dict(role='user',
        content='What is 17 + 25? Reply with just the number.')], temperature=0,seed=42,
        max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=streaming)
    if streaming:
        body['stream_options'] = dict(include_usage=True)
    key = next(row['api_key'] for row in gateway['clients'] if row['id']=='alpha')
    api = ChatClient('http://127.0.0.1:%d/v1'%gateway['listen_port'],api_key=key, timeout=20)
    with (audit/(name+'.wire')).open('xb') as wire:
        answer = api.complete(body,sink=wire.write)
    assert answer.finish_reason=='stop' and answer.message['content'].strip()=='42'
    return dict(id=answer.id,answer='42',body=body)


def exercise(fd, number, pending):
    out = audit/str(number)
    out.mkdir()
    data = dict(free=[], held=0, prelaunch=[], chats=[], transitions=[])
    def record():
        (out/'progress.json').write_text(json.dumps(data))
    seen, models = set(), set()
    def observe():
        rows = gpu.processes()
        owned = {os.getpid()}
        while True:
            new = {pid for pid,row in rows.items() if row['ppid'] in owned}
            if new<=owned:
                break
            owned |= new
        for pid in owned-{os.getpid()}:
            identity=(pid,rows[pid]['start_ticks'])
            seen.add(identity)
            argv=rows[pid].get('argv',[])
            if len(argv)>1 and argv[1]=='serve' and Path(argv[0]).name=='q4t':
                assert '--no-mtp' in argv and '--mtp' not in argv
                models.add(identity)
        assert len(models)<=1
    stopped(number-1)
    argv = [pkg/'engine/q4t','service','run','--state',state,'--package',pkg,
            '--manifest-sha256',plan['fixture']]
    with child_subreaper(), ExitStack() as hold, (out/'service.log').open('xb') as log:
        select_light(hold,data)
        print('launch',number,'held',data['held'],'free',data['free'][-1],flush=True)
        record()
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                pass_fds=(fd,),start_new_session=True)
        try:
            deadline = time.monotonic()+155
            released = False
            while time.monotonic()<deadline:
                assert proc.poll() is None, 'service exited early'
                observe()
                if models and not released:
                    hold.close()
                    released = True
                    print('light process observed',number,flush=True)
                if not released:
                    free=memory.read()['available_bytes']
                    data['prelaunch'].append(free)
                    assert required['light']<=free<required['primary']
                try:
                    snap = control.request(sid,'status',timeout=1)
                except (OSError,ValueError,RuntimeError,TimeoutError):
                    snap = {}
                current = (snap.get('business_ready'),snap.get('model_generation'),snap.get('phase'))
                if not data['transitions'] or tuple(data['transitions'][-1])!=current:
                    data['transitions'].append(current)
                    record()
                if snap.get('business_ready'):
                    pid = snap['model_pid']
                    assert released and (pid,next(iter(models))[1]) in models
                    assert sha(Path('/proc',str(pid),'exe'))==plan['engine']
                    assert snap['model_generation']==number
                    data['ready']={k:snap[k] for k in ('guardian_pid','controller_pid','gateway_pid',
                                                       'model_pid','model_generation','business_ready')}
                    break
                time.sleep(.25)
            else:
                raise TimeoutError('business readiness')
            data['chats'].append(chat(str(number),number==2))
            for _ in range(50):
                actual=policy()
                if actual['selected']=='light' and actual['completed_generation']==1:
                    break
                time.sleep(.1)
            assert actual['selected']=='light' and actual['completed_generation']==1
            if pending:
                assert actual['pending']==pending['pending'] and actual['history']==pending['history']
                data['chats'].append(chat('after',False))
            else:
                assert actual['pending'] is None and len(actual['history'])==1
            data.update(policy=actual, models=sorted(models))
            observe()
            check=control.request(sid,'status')
            assert check['business_ready'] and check['model_pid']==pid
            record()
            print('ready and answered',number,flush=True)
        finally:
            hold.close()
            try:
                if proc.poll() is None:
                    reply = control.request(sid,'stop',timeout=45)
                    assert reply.get('cleanup_confirmed') is True
                    assert proc.wait(timeout=30)==0
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=25)
                until=time.monotonic()+6
                while True:
                    try:
                        reaped,_=os.waitpid(-1,os.WNOHANG)
                    except ChildProcessError:
                        break
                    if not reaped:
                        assert time.monotonic()<until
                        time.sleep(.05)
                remaining=gpu.processes()
                assert not any(remaining.get(pid,{}).get('start_ticks')==tick for pid,tick in seen)
                child.verify_lease(fd,gpu.common_lock())
                record()
    data.update(stopped=stopped(number),ports_free=True,all_reaped=True,returncode=proc.returncode)
    write(out/'result.json',data)


def check_fixture():
    assert sha(pkg/'manifest.json')==plan['fixture'] and sha(pkg/'engine/q4t')==plan['engine']
    for name, digest in plan['source'].items():
        assert sha(repo/name)==sha(pkg/'source'/name)==digest
    assert read(state/'service.json')['manifest_sha256']==plan['fixture']
    assert read(pkg/'manifest.json')['recovery_profile_policy']==plan['policy']


def worker():
    fd=int(os.environ['Q4T_MANAGED_LEASE_FD'])
    child.verify_lease(fd,gpu.common_lock())
    assert socket.if_nameindex()==[(1,'lo')] and Path('/proc/self/ns/net').stat().st_ino!=int(os.environ['PARENT_NET'])
    assert resource.getrlimit(resource.RLIMIT_CORE)==(1,1)
    check_fixture()
    assert not policy()['history']
    exercise(fd,1,None)
    pending = prepare_interrupted()
    exercise(fd,2,pending)
    assert policy()['pending']==pending['pending'] and policy()['history']==pending['history']
    check_fixture()
    print('verified',stopped(2),flush=True)


def launch():
    check_fixture()
    assert not lease.exists() and not audit.exists()
    stopped(0)
    audit.mkdir()
    setup = '''set -eu
ip link set lo up
test "$(ip -o link show | wc -l)" = 1
test -z "$(ip route show default)"
exec /usr/bin/prlimit --core=1:1 -- setpriv --reuid "$1" --regid "$2" --init-groups --reset-env env NO_PROXY="*" PARENT_NET="$3" timeout --kill-after=30s "$4" /usr/bin/python3 -B "$5" --output "$6" --compute-backend nvml --nvml-session --inherit-lease -- /usr/bin/python3 -IBu "$7" worker
'''
    cmd=['sudo','-n','unshare','--net','sh','-ec',setup,'q4t-promotion',str(os.getuid()),str(os.getgid()),
         str(Path('/proc/self/ns/net').stat().st_ino),str(limits['seconds']),
         repo/'tools/evalscope/gpu_exclusive.py',lease,Path(__file__)]
    subprocess.run(cmd,cwd=repo,check=True,timeout=limits['seconds']+45)
    exit_record=read(lease/'exit.json')
    verify_lease_samples(exit_record,[json.loads(s) for s in (lease/'nvml-queries.jsonl').read_bytes().splitlines()])
    assert exit_record['status']=='COMPLETED' and exit_record['child_returncode']==0
    print('strict lease verified',flush=True)


if __name__=='__main__':
    worker() if sys.argv[1:]==['worker'] else launch()
