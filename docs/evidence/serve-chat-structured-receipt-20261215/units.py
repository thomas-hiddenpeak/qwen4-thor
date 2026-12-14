import os,sys,subprocess,concurrent.futures
from pathlib import Path
stage=Path(__file__).resolve().parent
c6,c7=map(lambda x:str(Path(x).resolve()),sys.argv[1:3])
runs=dict(python='tools/examples/test_chat_client.py',history='tools/examples/test_tool_recovery.py',bridge='tools/serve_protocol/test_bridge.py',receipts='tools/serve_protocol/test_client_receipts.py',project='tools/project_tasks/test_tasks.py',node7='tools/examples/js/test_chat_client.mjs',node6='tools/examples/js/test_chat_client.mjs')
def unit(name):
    cmd=[sys.executable,'-IB','tools/ci/selected_unit.py',runs[name]]
    env=dict(os.environ,Q4T_NODE_SDK_DIR=c6 if name=='node6' else c7,Q4T_NODE_SDK_VERSION='6.34.0' if name=='node6' else '7.47.0')
    with (stage/(name+'.log')).open('xb') as log:
        result=subprocess.run(cmd,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=120)
    print(name,result.returncode,flush=True)
    return result.returncode
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
    status=list(pool.map(unit,list(sys.argv[3:]) or runs))
sys.exit(max(status))
