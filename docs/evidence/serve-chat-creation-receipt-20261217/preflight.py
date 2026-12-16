from pathlib import Path
import gzip,hashlib,json,sys,subprocess
w=Path(__file__).resolve().parent
root=w.parents[1];sys.path.insert(0,str(root))
from tools.serve_audit.refresh_release_handoff import verify_registration
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_bytes())
e=root/'docs/evidence'
u=read(w/'native.json');m=w/'identity/generated/q4t/server/chat_protocol_sources.json'
assert sha(w/'q4t')==u['engine'] and sha(m)==u['source_manifest']
assert len(read(m))==1156 and all(sha(root/k)==v for k,v in read(m).items())
assert all(sha(w/k)==v for k,v in u['objects'].items())
i=read(w/'ingress.json')
prior=json.loads(gzip.decompress((e/'serve-responses-creation-receipt-20261217/ingress.json.gz').read_bytes()))
assert i['binary']!=prior['binary'] and len(i['objects'])==22
assert all(sha(w/'ingress-obj'/k)==v['object'] for k,v in i['objects'].items())
assert sha(w/'q4t-ingress')==i['binary']
pins={k:v for row in i['objects'].values() for k,v in row['inputs'].items()}
assert len(pins)==91 and all(sha(root/k)==v for k,v in pins.items())
pub=read(e/'serve-storage-guard-release-20261216/issued.json')['publication']
verify_registration(Path('/home/rm01/models/dev/qwen4-thor/build'),pub,stopped_handoff=True)
for p in ['device.py','business.py','run.py']:compile((w/p).read_bytes(),p,'exec')
for n,a in [('first',4),('second',46)]:
    assert f'{a} tests, {a} passed, 0 failed, 0 skipped' in (w/(n+'.log')).read_text()
print(pub['publication_revision'],pub['desired'],u['engine'],u['protocol'],i['binary'])
assert len(read(w/'offline.json'))==13 and (w/'output.log').read_text().endswith('OK\n')
assert len(read(w/'ingress.json')['objects'])==22
for exe in ['q4t-live-webrtc','q4t-live-sip','q4t-sip-media']:assert (w/exe).is_file()
assert not (root/'.q4t-work'/w.name/'after').exists()
assert (w/'rehearse.log').read_text().count("'status': 'completed'")==2
