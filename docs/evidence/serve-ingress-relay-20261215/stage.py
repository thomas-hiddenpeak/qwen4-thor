"""One strict lease, HTTP fixtures first, then the isolated real-engine probe."""
import hashlib, json, os, subprocess, sys
from pathlib import Path

stage=Path(__file__).resolve().parent
root=stage.parents[1]
area=Path(sys.argv[1]).resolve()
lease=int(os.environ['Q4T_MANAGED_LEASE_FD'])
sys.path.insert(0,str(root))
from tools.serve_startup_memory.native_pool_stage import verify_device_lease
verify_device_lease(lease)
env=dict(os.environ,Q4T_TEST_OUTPUT_DIR=str(area/'http'))
def run(*args,log=None,device=False):
    verify_device_lease(lease)
    with (area/(log+'.log')).open('xb') as out:
        subprocess.run([sys.executable,'-IB',*args],env=env,cwd=root,stdout=out,stderr=subprocess.STDOUT,pass_fds=(lease,) if device else (),check=True)
    verify_device_lease(lease)
for name,folder in [('baseline','serve-body-headroom-20261214'),('candidate',stage.name)]:
    binary=stage.parent/folder/'q4t-ingress'
    assert hashlib.sha256(binary.read_bytes()).hexdigest()==json.loads((binary.parent/'native.json').read_bytes())['ingress']
    run('tools/serve_reliability/ingress_body.py',binary,area/(name+'.json'),*(['--baseline'] if name=='baseline' else []),log=name)
cases=['authentication_precedes_body_reads_and_recovery_error','header_body_limit_rejects_without_consuming_large_body','synchronous_upload_receives_the_body_limit_error','buffered_upload_relays_only_a_final_upstream_error','large_inline_request_and_response_preserve_exact_bytes','downstream_disconnect_closes_upstream_without_replay']
run('tools/serve_recovery/test_native_ingress.py','--ingress',binary,'-v',*['NativeTests.test_'+v for v in cases],log='http')
run(stage/'device.py',area/'device',log='device',device=True)
