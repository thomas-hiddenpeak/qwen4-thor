from pathlib import Path
import ctypes, hashlib,os,sys,subprocess,json
assert ctypes.CDLL(None).prctl(36,1,0,0,0)==0
d=Path(__file__).resolve().parent / sys.argv[1]
app=d/'owner'
for name in ('q4t-sip-media','q4t-live-webrtc'):
    if not (d/name).exists():(d/name).hardlink_to(app)
sha=hashlib.sha256(app.read_bytes()).hexdigest()
report={}
for mode in ('idle','reuse','echild'):
    r=subprocess.run([app,mode,sha],timeout=12,text=True,capture_output=True)
    count=0
    while True:
        try:os.waitpid(-1,0);count+=1
        except ChildProcessError:break
    report[mode]=dict(code=r.returncode,extra=count,stdout=r.stdout.strip())
print(json.dumps(report,indent=2))
