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
assert len(u['objects'])==15 and all(sha(w/k)==v for k,v in u['objects'].items())
i=read(w/'ingress.json')
base=e/'serve-dense-json-admission-20261217'
assert i==json.loads(gzip.decompress((base/'ingress.json.gz').read_bytes()))
assert sha(w/'q4t-ingress')==i['binary']
pins={k:v for row in i['objects'].values() for k,v in row['inputs'].items()}
assert len(pins)==91 and all(sha(root/k)==v for k,v in pins.items())
pub=read(e/'serve-storage-guard-release-20261216/issued.json')['publication']
verify_registration(Path('/home/rm01/models/dev/qwen4-thor/build'),pub,stopped_handoff=True)
for p in ['device.py','business.py','run.py']:compile((w/p).read_bytes(),p,'exec')
log=(w/'unit.log').read_text()
tests=(w/'list.txt').read_text().splitlines()
assert len(tests)==22 and all('[PASS] '+k in log for k in tests)
assert '0 failed, 0 skipped' in log
for exe in ['q4t-live-webrtc','q4t-live-sip','q4t-sip-media']:assert (w/exe).is_file()
assert not (root/'.q4t-work'/w.name/'after').exists()
assert not (root/'.q4t-work'/w.name/'lease').exists()
assert 'gpu-exclusive' not in subprocess.check_output(['lslocks','--notruncate'],text=True)
print(pub['publication_revision'],pub['desired'],u['engine'],u['protocol'],i['binary'],len(tests))


assert sha(w/'candidate')==read(w/'candidate-link.json')['binary']
assert sha(w/'baseline')==read(w/'baseline-link.json')['binary']
assert all('[FAIL] '+x in (w/'baseline.log').read_text() for x in (w/'repro.txt').read_text().splitlines())
assert read(w/'self.log')['mutation_checks']==41 and not read(w/'self.log')['errors']
