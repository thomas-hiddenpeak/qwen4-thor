from pathlib import Path
import subprocess,sys
root=Path(sys.argv[1])
for role,executable in zip(('before','candidate'),sys.argv[2:],strict=True):
    ret=subprocess.run([sys.executable,'-IB','tools/serve_reliability/ingress_pressure.py',
                        executable,root/(role+'.json')],timeout=20)
    print(role,ret.returncode,flush=True)
    assert ret.returncode==int(role=='before') and (root/(role+'.json')).is_file()
