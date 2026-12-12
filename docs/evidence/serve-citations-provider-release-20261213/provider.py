"""Run the opt-in HTTPS tool against a real 401 on each compiled release program."""
from contextlib import closing
import gzip
import hashlib
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
STAGE = ROOT/'build'/HERE.name
sys.path[:0]=[str(STAGE),str(HERE.parent/'serve-shell-provider-retry-20261213'),str(ROOT)]
from fixture import Handler, certificate, server
import capacity
from tools.evalscope import gpu_exclusive
from tools.serve_recovery.child import verify_lease


def exercise(port, ca, keys, model, cap, folder, endpoint, credential):
    tls=ssl.create_default_context(cafile=ca)
    wires={}

    def call(label, method, path, payload=None):
        with closing(HTTPSConnection('127.0.0.1', port, context=tls, timeout=150)) as http:
            http.request(method,'/v1'+path,None if payload is None else json.dumps(payload),
                         {'Authorization':'Bearer '+keys['alpha'],'Content-Type':'application/json'})
            response=http.getresponse()
            body=response.read(1<<20)
            assert response.status==200 and len(body)<1<<20 and credential.encode() not in body
            wires[label]=body.decode()
            return json.loads(body)

    net=dict(type='allowlist',allowed_domains=['127.0.0.1'],domain_secrets=[dict(
        domain='127.0.0.1',name='REJECTED_KEY',value=credential)])
    container=call('workspace','POST','/containers',dict(name='release-provider',network_policy=net))['id']
    command='printf pending > partial.txt; curl -fsS -H "Authorization: Bearer $REJECTED_KEY" '+endpoint
    request=dict(model=model,temperature=0,reasoning={'effort':'none'},max_output_tokens=600,store=False,
                 max_tool_calls=1,input='Call the shell once with exactly this command:\n'+command,
                 tools=[dict(type='shell',allowed_callers=['direct'],environment=dict(
                     type='container_reference',container_id=container))],tool_choice={'type':'shell'})
    args=dict(ca=ca,base=f'https://127.0.0.1:{port}/v1',key=keys['alpha'],payload=request)
    executable=capacity.sdk['sdks']['python-3.55.1']
    proc=subprocess.run([executable,'-IB',HERE/'provider_client.py'],input=json.dumps(args).encode(),
                        capture_output=True,timeout=170)
    if proc.returncode:
        raise RuntimeError('Official SDK did not return the expected provider error')
    observed=json.loads(proc.stdout)
    raw=json.dumps(observed)
    assert credential not in raw and all(value not in raw for value in keys.values())
    (folder/'provider-sdk.json').write_text(raw+'\n')
    assert observed['sdk']=='3.55.1' and observed['expected_error'] and len(observed['attempts'])==1,[
        (r['status'],r['retry']) for r in observed['attempts']]
    attempt,=observed['attempts']
    prior=HERE.parent/'serve-public-project-provider-20261213/http.json.gz'
    real=json.loads(gzip.decompress(prior.read_bytes()))['upstream-error']
    assert attempt==dict(status=502,retry='false',body=real)
    wires['provider-rejection']=attempt['body']
    assert not call('files','GET','/containers/'+container+'/files')['data']
    chat=call('chat','POST','/chat/completions',dict(model=model,temperature=0,reasoning_effort='none',
              max_tokens=64,messages=[dict(role='user',content='What is 17 + 25? Reply only with the number.')]))
    assert chat['choices'][0]['message']['content'].strip()=='42'
    assert len(wires)==4 and all(credential not in v for v in wires.values())
    (folder/'http.json.gz').write_bytes(gzip.compress(json.dumps(wires).encode(),mtime=0))
    return dict(model_requests=2,requests=len(wires),sdk=observed['sdk'],posts=len(observed['attempts']),
                retry=attempt['retry'],public_error_sha256=hashlib.sha256(real.encode()).hexdigest(),
                container=container,rollback_files=0,independent_answer='42')


def main():
    os.umask(0o077)
    fd=int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_lease(fd,gpu_exclusive.common_lock())
    before=capacity.protected()
    output=capacity.out
    tls=certificate(output/'origin-tls')
    secret=secrets.token_hex(24)
    counts=[]

    class Origin(Handler):
        def do_GET(self):
            assert self.path=='/receipt' and self.headers.get('Authorization')=='Bearer '+secret
            counts.append(401)
            self.send_response(401)
            self.send_header('Content-Length','0')
            self.end_headers()

    try:
        with server(Origin,tls) as port:
            endpoint=f'https://127.0.0.1:{port}/receipt'
            policy=output/'operator.json'
            policy.write_text(json.dumps(dict(version=1, endpoint=endpoint, scopes=['client:alpha'],
                fetch=dict(public_networks=False, allowed_networks=['127.0.0.1/32'],ports=[port],
                           ca_file=tls['certificate'],timeout_ms=4000))))
            results={}
            for role in ('primary','fallback'):
                n=len(counts)
                results[role]=capacity.perform(role,'primary',fd,before,network_policy=policy,
                                             actor=lambda *args:exercise(*args,endpoint,secret))
                assert counts[n:]==[401]
                assert results[role]['status']=='PASS' and results[role]['ports_free']
        result=dict(roles=results,provider_statuses=counts,protected_unchanged=before==capacity.protected())
        assert result['protected_unchanged']
        (output/'provider.json').write_text(json.dumps(result,indent=2)+'\n')
        print('Two exact release programs: one official SDK POST and one upstream 401 each; Chat returned 42.',flush=True)
    finally:
        Path(tls['key']).unlink(missing_ok=True)


if __name__=='__main__':
    main()
