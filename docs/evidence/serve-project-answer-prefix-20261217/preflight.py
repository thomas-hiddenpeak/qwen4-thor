from pathlib import Path
import gzip,hashlib,json,sys
w=Path(__file__).resolve().parent
root=w.parents[1];sys.path.insert(0,str(root))
n=w.with_name('serve-dense-json-admission-20261217')
from tools.serve_audit.refresh_release_handoff import verify_registration
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_bytes())
e=root/'docs/evidence'
u=read(n/'native.json');m=n/'identity/generated/q4t/server/chat_protocol_sources.json'
assert sha(n/'q4t')==u['engine'] and sha(m)==u['source_manifest']
assert len(read(m))==1156 and all(sha(root/k)==v for k,v in read(m).items())
assert u==read(e/n.name/'native.json')
i=read(n/'ingress.json')
assert i==json.loads(gzip.decompress((e/n.name/'ingress.json.gz').read_bytes()))
assert sha(n/'q4t-ingress')==i['binary']
pins={k:v for row in i['objects'].values() for k,v in row['inputs'].items()}
assert len(pins)==91 and all(sha(root/k)==v for k,v in pins.items())
pub=read(e/'serve-storage-guard-release-20261216/issued.json')['publication']
verify_registration(Path('/home/rm01/models/dev/qwen4-thor/build'),pub,stopped_handoff=True)
for p in ['action.py','device.py','business.py','run.py']:compile((w/p).read_bytes(),p,'exec')
assert all((n/name).is_file() for name in ['q4t-live-webrtc','q4t-live-sip','q4t-sip-media'])
assert not (root/'.q4t-work'/w.name).exists()
assert 'Ran 32 tests' in (w/'unit.log').read_text() and (w/'unit.log').read_text().strip().endswith('OK')
assert len((w/'dry.log').read_text().splitlines())==4
print(pub['publication_revision'],pub['desired'],u['engine'],u['protocol'],i['binary'],len(read(m)),len(pins))
