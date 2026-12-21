"""Exercise the path from session creation to file download with two lost confirmations."""
import base64
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = Path.cwd()
sys.path.insert(0,str(ROOT))
from tools.evalscope.gpu_exclusive import common_lock
from tools.serve_recovery.child import verify_lease


def load(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def main(installed, sdk, out):
    assert __debug__ and out.is_relative_to(ROOT/'.q4t-work')
    lease = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_lease(lease,common_lock())
    evidence = ROOT/'docs/evidence'
    prior = evidence/'serve-upload-integers-20261220'
    host = ROOT/'build'/prior.name/'host'
    ingress = ROOT/'build/serve-compact-parent-20261220/q4t-ingress'
    pins = load(prior/'host-link.json')
    assert all(digest(ROOT/p)==h for p,h in pins['inputs'].items())
    assert digest(host)==pins['binary'] and digest(ingress)==load(prior/'tls.json')['ingress']
    protected = runpy.run_path(str(prior/'driver.py'))['protected']
    before = protected(installed)
    # The transport fixture has no capabilities route. Reuse the recorded
    # candidate response. Never assume the installed engine supports it.
    record = json.loads(gzip.decompress((evidence/'serve-file-recovery-20261217/observation.json.gz').read_bytes()))
    caps = json.loads(base64.b64decode(record['base64']['capabilities.wire']))
    out.mkdir(mode=0o700)
    os.environ.update(Q4T_FILES_HOST=str(host),Q4T_FILES_INGRESS=str(ingress),Q4T_TEST_OUTPUT_DIR=str(out))
    from tools.serve_responses.test_files_transport import Stack, certificates
    cert = out/'cert'
    certificates(cert)
    server = Stack(out/'service',cert,native=True,tls=True,prefix='/receipt',json_limit=65536)
    data = dict(host=digest(host),ingress=digest(ingress),calls={},model_starts=0)
    payload = b'four\x00two\n\xff\x80'
    env = {k:v for k,v in os.environ.items()
           if not k.startswith(('OPENAI_', 'AZURE_OPENAI_', 'Q4T_MANAGED_LEASE_'))}
    env.update(NODE_EXTRA_CA_CERTS=str(cert/'ca.pem'),PYTHONDONTWRITEBYTECODE='1')
    try:
        paths = load(sdk)
        for tag in runpy.run_path(str(evidence/'serve-multipart-receipt-helpers-20261221/verify.py'))['TAGS']:
            python = tag.startswith('python-')
            for mode in (['sync','async'] if python else ['node']):
                label = tag+'-'+mode
                spec = dict(filename='业务资料.txt',purpose='user_data',mime_type='text/plain',bytes=len(payload),
                            expires_after=dict(anchor='created_at',seconds=3600))
                config = dict(tag=label,mode=mode,url=f'https://127.0.0.1:{server.port}/receipt/v1',
                    ca=str(cert/'ca.pem'),owner=server.key,spec=spec,hex=payload.hex(),
                    caps={k:caps[k] for k in ('files','uploads')})
                cmd = ([paths[tag],'-IB',HERE/'tls_client.py'] if python else
                       ['node',HERE/'tls_client.mjs',paths[tag]])
                child = subprocess.run(cmd,input=json.dumps(config).encode(),capture_output=True,
                                       env=env,timeout=18)
                (out/(label+'.log')).write_bytes(child.stderr+child.stdout)
                child.check_returncode()
                observed = json.loads(child.stdout)
                assert observed['version']==tag.split('-')[1] and len(observed['events'])==10
                file_id = observed['events'][9][6]
                status,body = server.request('GET','/v1/files/'+file_id+'/content')
                assert status==200 and body==payload and body!=payload[5:]+payload[:5]
                observed.update(download=sha256(body).hexdigest(),download_status=status)
                status,body = server.request('POST','/v1/uploads',json.dumps(dict(spec,q4t_replay_only=True)),
                    {'Content-Type':'application/json','Authorization':'Bearer '+server.other_key,
                     'Idempotency-Key':label+'-use'})
                code = json.loads(body).get('error',{}).get('code')
                assert (status,code)==(409,'stored_write_outcome_unknown'), (status,code)
                data['calls'][label] = dict(observed,other=[status,code])
                print(label,'verified',flush=True)
        assert server.error is None
    finally:
        server.close()
        (out/'trace.json').write_text(json.dumps(data))
        (server.directory/'ingress.json').unlink(missing_ok=True)
        (server.directory/'policy.json').unlink(missing_ok=True)
        shutil.rmtree(cert)
        verify_lease(lease,common_lock())
        assert protected(installed)==before
    assert server.backend.returncode==0 and server.entry.returncode in (0,-15) and not server.thread.is_alive()
    ready = load(server.directory/'ready.json')
    for port in (server.port,ready['port'],ready['operations']):
        with socket.socket() as sock:
            sock.settimeout(1)
            assert sock.connect_ex(('127.0.0.1',port))!=0
    objects = [load(p)['record'] for p in (server.directory/'objects').glob('*.json') if not p.name.startswith('.')]
    sessions = {}
    files = set()
    receipts = 0
    for row in objects:
        if row['id'].startswith('upload_'):
            item = row['data']
            public = item['upload']
            assert item['parts']==[]
            sessions[row['id']] = dict(status=public['status'],file=public.get('file',{}).get('id'),
                parts=item.get('completed_parts',[]),received=item['received_bytes'])
        if row['id'].startswith('file_'):
            files.add(row['id'])
        receipts += int(row['id'].startswith('storedkey_'))
    data.update(files=sorted(files),sessions=sessions,receipts=receipts,closed=True,
                ports_free=True,protected=len(before),unchanged=True)
    (out/'tls.json').write_text(json.dumps(data,indent=2)+'\n')
    assert len(files)==10 and len(sessions)==20 and receipts==40
    print('verified',len(files),'files,',receipts,'receipts, protected',len(before))


if __name__=='__main__':
    main(*(Path(arg).resolve() for arg in sys.argv[1:]))
