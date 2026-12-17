from pathlib import Path
import hashlib,json,sys,subprocess,os
w=Path(__file__).resolve().parent
root=w.parents[1];sys.path.insert(0,str(root))
from tools.serve_audit.refresh_release_handoff import verify_registration
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_bytes())
e=root/'docs/evidence'
u=read(w/'native.json');m=w/'identity/generated/q4t/server/chat_protocol_sources.json'
assert sha(w/'q4t')==u['engine'] and sha(m)==u['source_manifest']
assert len(read(m))==1157 and all(sha(root/k)==v for k,v in read(m).items())
assert len(u['objects'])==385 and all(sha(w/k)==v for k,v in u['objects'].items())
i=read(w/'ingress.json')
assert len(i['objects'])==22 and sha(w/'q4t-ingress')==i['binary']
assert all(sha(w/'ingress-obj'/k)==v['object'] for k,v in i['objects'].items())
pins={k:v for row in i['objects'].values() for k,v in row['inputs'].items()}
assert len(pins)==91 and all(sha(root/k)==v for k,v in pins.items())
pub=read(e/'serve-combined-delivery-20261217/issued.json')['publication']
installed=Path('/home/rm01/models/dev/qwen4-thor/build')
verify_registration(installed,pub,stopped_handoff=True)
assert pub['publication_revision']==794 and pub['desired']=='STOPPED'
assert pub['engine']==u['prior'] and i['prior']==sha(installed/'service/bin/q4t-ingress')
for p in ['device.py','business.py','run.py']:compile((w/p).read_bytes(),p,'exec')
def log(p):return (w/p).read_text()
assert '32 passed, 1 failed, 0 skipped' in log('selected.log') and '1 passed, 0 failed, 0 skipped' in log('recheck.log')
assert '2 tests, 0 passed, 2 failed' in log('header-before.log') and '10 tests, 10 passed, 0 failed, 0 skipped' in log('affected.log')
assert '1 passed, 0 failed, 0 skipped' in log('config2.log') and 'Ran 45 tests' in log('contract.log') and log('contract.log').strip().endswith('OK')
assert len(read(w/'sdk.json'))==6 and read(w/'self2.log')['mutation_checks']==41 and not read(w/'self2.log')['errors']
assert not log('semantics.log').strip()
assert sha(w/'units')==read(w/'units-link.json')['binary']
assert u['engine']==read(w/'units-link.json')['engine']
for row in ['before','after']:
    seen=[json.loads(s) for s in log(row+'.jsonl').splitlines()]
    assert len(seen)==6 and len({p['resource']['id'] for p in seen})=={'before':6,'after':3}[row]
assert {k for k,v in read(w/'r1/chat_protocol_sources.json').items() if v!=read(m)[k]}=={'src/server/files_http.cpp'}
for exe in ['q4t-live-webrtc','q4t-live-sip','q4t-sip-media']:assert sha(w/exe)==sha(installed/'service/engine'/exe)
assert not (root/'.q4t-work'/w.name/'prefix/after').exists()
assert not (root/'.q4t-work'/w.name/'prefix/lease').exists()
assert 'gpu-exclusive' not in subprocess.check_output(['lslocks','--notruncate'],text=True)
space=os.statvfs(w)
assert space.f_bavail*space.f_frsize>12*2**30
print(pub['publication_revision'],pub['desired'],u['engine'],u['protocol'],i['binary'],flush=True)
