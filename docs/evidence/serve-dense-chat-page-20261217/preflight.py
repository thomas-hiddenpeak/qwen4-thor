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
prior=json.loads(gzip.decompress((e/'serve-chat-creation-receipt-20261217/ingress.json.gz').read_bytes()))
assert i==prior and len(i['objects'])==22
assert all(sha(w/'ingress-obj'/k)==v['object'] for k,v in i['objects'].items())
assert sha(w/'q4t-ingress')==i['binary']
pins={k:v for row in i['objects'].values() for k,v in row['inputs'].items()}
assert len(pins)==91 and all(sha(root/k)==v for k,v in pins.items())
pub=read(e/'serve-storage-guard-release-20261216/issued.json')['publication']
verify_registration(Path('/home/rm01/models/dev/qwen4-thor/build'),pub,stopped_handoff=True)
for p in ['device.py','business.py','run.py']:compile((w/p).read_bytes(),p,'exec')
log=(w/'after.log').read_text()
tests=(w/'targets.txt').read_text().splitlines()
assert len(tests)>=7 and all('[PASS] '+k in log for k in tests)
assert '0 failed, 0 skipped' in log
assert '[FAIL] chat_storage_charges_dense_message_trees' in (w/'before.log').read_text()
assert 'dense projection=0 status=200 checks=0 held=0' in (w/'before.log').read_text()
for exe in ['q4t-live-webrtc','q4t-live-sip','q4t-sip-media']:assert (w/exe).is_file()
assert not (root/'.q4t-work'/w.name/'after').exists()
assert not (root/'.q4t-work'/w.name/'lease').exists()
assert not __import__('subprocess').check_output(['git','diff','--name-only','--','include'])
print(pub['publication_revision'],pub['desired'],u['engine'],u['protocol'],i['binary'],len(tests))
