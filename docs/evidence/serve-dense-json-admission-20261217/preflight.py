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
assert len(i['objects'])==22 and i['binary']!=prior['binary']
assert [k for k,v in i['objects'].items() if prior['objects'][k]!=v]==['CMakeFiles/q4t_ingress.dir/src/server/http_request.cpp.o']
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
assert len(tests)==46 and 'http_dense_small_json_shares_live_workspace_and_releases_on_exit' in tests
for phase in ('before','after'):
    rows=[json.loads(s) for s in (e/w.name/(phase+'.jsonl')).read_text().splitlines()]
    assert [r['receive'] for r in rows]==([200]*6 if phase=='before' else [200,200,503,200,503,200])
    assert [r['local'] for r in rows]==[65535,65535,54089,54089,64037,64037]
    assert rows[-1]['dom_min_bytes']>3*1024**2
for exe in ['q4t-live-webrtc','q4t-live-sip','q4t-sip-media']:assert (w/exe).is_file()
assert not (root/'.q4t-work'/w.name/'after').exists()
assert not (root/'.q4t-work'/w.name/'lease').exists()
assert not __import__('subprocess').check_output(['git','diff','--name-only','--','include'])
print(pub['publication_revision'],pub['desired'],u['engine'],u['protocol'],i['binary'],len(tests))
