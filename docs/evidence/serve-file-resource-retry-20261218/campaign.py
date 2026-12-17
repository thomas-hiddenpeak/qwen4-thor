"""Lose real 200 responses after publication and verify each replay against private storage."""
import base64
import concurrent.futures
import contextlib
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

here = Path(__file__).resolve().parent
root = Path.cwd()
sys.path.insert(0,str(root))
from tools.serve_responses.test_files_transport import Stack, certificates, form

out = Path(sys.argv[2]).resolve()
assert (root/'build').resolve() in out.parents
out.mkdir(mode=0o700)
versions = json.loads(Path(sys.argv[1]).read_bytes())
selected = sys.argv[3:] or sorted(versions['sdks'])
cert = out/'cert'
certificates(cert)
pub = root/'docs/evidence/serve-combined-delivery-20261217/issued.json'
revision = json.loads(pub.read_bytes())['publication']['publication_revision']
assert revision == 794
report = dict(clients={},inputs={},records=[],closed=False,status='PENDING')


def archive(name, version):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw,'w') as z:
        entry = zipfile.ZipInfo(name+'/SKILL.md',(2026,12,18,0,0,0))
        z.writestr(entry, f'---\nname: {name}\ndescription: Read release {revision} v{version}.\n---\nRead release.txt.\n')
    return base64.b64encode(raw.getvalue()).decode()


def control(label, method, path, status, *, data=None, other=False, headers=None):
    fields = dict(headers or {})
    if other:
        fields['Authorization'] = 'Bearer '+server.other_key
    code, wire = server.request(method,path,data,fields)
    record = dict(label=label, method=method, path=path, status=code, other=other,
                  wire=wire.decode())
    report['records'].append(record)
    assert code==status,record
    return json.loads(wire)


def program(sdk):
    item = versions['sdks'][sdk]
    args = ([item,'-IB',here/'client.py'] if sdk.startswith('python-') else
            [versions['node'],here/'client.mjs',item])
    settings = dict(sdk=sdk, modes=report['inputs'][sdk], key=server.key,
                    url='https://127.0.0.1:'+str(server.port),ca=str(cert/'ca.pem'),
                    skill_resource=sdk!='python-2.8.1')
    child = subprocess.run(args,input=json.dumps(settings).encode(),capture_output=True,timeout=60,
                           env=dict(os.environ,NODE_EXTRA_CA_CERTS=settings['ca']))
    if child.returncode:
        (out/(sdk+'.err')).write_bytes(child.stderr)
        print('failed',sdk,flush=True)
        return sdk,None
    data = json.loads(child.stdout)
    (out/(sdk+'.json')).write_bytes(child.stdout)
    print('passed',sdk,flush=True)
    return sdk,data


try:
    with contextlib.closing(Stack(out/'stack',cert,json_limit=65536)) as server:
        for sdk in selected:
            inputs = report['inputs'][sdk] = {}
            for mode in (('sync','async') if sdk.startswith('python-') else ('async',)):
                name = 'q4t-'+sdk.replace('.','-')+'-'+mode
                text = f'q4t registration {revision} for {name}.\n'
                payload = form(text.encode()).replace(b'x.bin',b'release.txt')
                file = control('seed-'+name,'POST','/v1/files',200,data=payload,
                               headers={'Content-Type':'multipart/form-data; boundary=f'})['id']
                inputs[mode] = dict(name=name,text=text,file=file,archives=[archive(name,i) for i in (1,2)])
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            report['clients'] = dict(pool.map(program,selected))
        for sdk,client in report['clients'].items():
            if not client:
                continue
            for mode,results in client['reports'].items():
                ident = report['inputs'][sdk][mode]
                for kind,case in [('skills','skill'),('containers','container'),('files',None)]:
                    rid = results[case]['attempts'][0]['reply']['id'] if case else ident['file']
                    control('absent-'+kind+'-'+ident['name'],'GET','/v1/'+kind+'/'+rid,404)
        if all(report['clients'].values()):
            for path in ('/v1/skills','/v1/containers','/v1/files'):
                assert control('empty','GET',path,200)['data']==[]
            report['status']='PASS'
finally:
    if 'server' in globals():
        report['closed'] = (server.entry.poll() is not None and server.backend.poll() is not None
                            and not server.thread.is_alive() and server.error is None)
    (out/'report.json').write_text(json.dumps(report,indent=2))
assert report['status']=='PASS' and report['closed']
