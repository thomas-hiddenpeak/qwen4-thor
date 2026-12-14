"""Observe the launched Thor CPU workers at the first read. No model is loaded."""
import hashlib,json,os,resource,signal,socket,time
from pathlib import Path
stage=Path(__file__).resolve().parent
program=stage/'q4t'
engine=json.loads((stage/'native.json').read_bytes())['candidate_engine']
assert hashlib.sha256(program.read_bytes()).hexdigest()==engine
M=1024**2
names={'asr-statistics':2,'file-audio':30,'file-document':120,'file-fetch':35,
       'file-legacy':120,'file-pdf':120,'file-video':30,'file-webp':30,'mcp':35,
       'speech-codec-stream':30,'speech-encode':30,'web-page':35}
resources=('AS','STACK','NOFILE','CPU','CORE')
limits={n:getattr(resource,'RLIMIT_'+n) for n in resources}
def observe(pid):
    return {n:resource.prlimit(pid,r) for n,r in limits.items()}
original=observe(0)
choices=dict(AS=(1536*M,3072*M),STACK=(4*M,16*M),NOFILE=(24,64),CPU=(1,300))
parent=os.getpid()
records=[]
for name,cap in names.items():
    left,right=socket.socketpair()
    pid=os.fork()
    if not pid:
        try:
            left.close()
            os.dup2(right.fileno(),3)
            os.set_inheritable(3,True)
            for n,setting in choices.items():resource.setrlimit(limits[n],setting)
            os.execve(program,['q4t-'+name,'--'+name+'-worker',str(parent),str(2048*M)],
                      dict(LC_ALL='C',CUDA_VISIBLE_DEVICES='',MALLOC_ARENA_MAX='1'))
        except BaseException:os._exit(126)
    right.close()
    row=dict(name=name,pid=pid)
    try:
        end=time.monotonic()+4
        while time.monotonic()<end:
            if os.waitid(os.P_PID,pid,os.WEXITED|os.WNOHANG|os.WNOWAIT):break
            values=observe(pid)
            if values['CPU'][1]==cap:
                row['actual']=values
                row['engine']=os.path.samefile(program,Path('/proc',str(pid),'exe'))
                break
            time.sleep(.005)
    finally:
        left.close()
        end=time.monotonic()+3
        while time.monotonic()<end and not os.waitid(os.P_PID,pid,os.WEXITED|os.WNOHANG|os.WNOWAIT):
            time.sleep(.01)
        if not os.waitid(os.P_PID,pid,os.WEXITED|os.WNOHANG|os.WNOWAIT):os.kill(pid,signal.SIGKILL)
        row['exit']=os.waitstatus_to_exitcode(os.waitpid(pid,0)[1])
        records.append(row)
        (stage/'children.json').write_text(json.dumps(dict(engine=engine,settings=choices,
                owner_unchanged=observe(0)==original,workers=records),indent=2)+'\n')
    assert row.get('engine') and row['exit']>=0,row
    assert row['actual']==dict(AS=(1536*M,2048*M),STACK=(4*M,8*M),NOFILE=(24,32),
                               CORE=(0,0),CPU=(1,cap)),row
    print(name,'limits verified, reaped',row['exit'],flush=True)
assert observe(0)==original
assert not os.path.exists('/proc/self/task/'+str(parent)+'/children') or not Path('/proc/self/task',str(parent),'children').read_text().strip()
