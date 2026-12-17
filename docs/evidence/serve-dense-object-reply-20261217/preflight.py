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
assert len(u['objects'])==8 and all(sha(w/k)==v for k,v in u['objects'].items())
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
assert len(tests)==100 and all('[PASS] '+k in log for k in tests)
assert '0 failed, 0 skipped' in log
for exe in ['q4t-live-webrtc','q4t-live-sip','q4t-sip-media']:assert (w/exe).is_file()
assert not (root/'.q4t-work'/w.name/'after').exists()
assert not (root/'.q4t-work'/w.name/'lease').exists()
assert 'gpu-exclusive' not in subprocess.check_output(['lslocks','--notruncate'],text=True)
print(pub['publication_revision'],pub['desired'],u['engine'],u['protocol'],i['binary'],len(tests))

assert all(v==0 for v in read(w/'suites.json')['exits'].values())
assert read(w/'self.log')['mutation_checks']==41 and not read(w/'self.log')['errors']
assert sha(w/'probe')==read(w/'link.json')['probe_sha256']
assert sha(w/'unit')==read(w/'link.json')['unit_sha256']
def cases(name):
    data=[json.loads(line) for line in (w/(name+'.jsonl')).read_text().splitlines()]
    assert len(data)==len({v['case'] for v in data})==18
    return {v['case']:v for v in data}
before,after=cases('before'),cases('after')
assert before.keys()==after.keys()
for name,v in after.items():
    if name in ('get','get_copy','metadata','items','list'):
        assert (v['http'],v['code'])==(503,'object_reply_memory_exhausted')
    elif name in ('put','put_copy','update','batch','large'):
        assert (v['http'],v['code'])==(503,'object_write_memory_exhausted')
    elif name=='foreign':assert v['http']==404
    else:assert v['http']==200
    assert not v['remaining'] and not v['unknown'] and v['workers']==1
    assert before[name]['http']==(404 if name=='foreign' else 503 if name in ('items','large') else 200)
assert all(after[k]['calls']==2 for k in ('get_copy','put_copy','get_ok','put_ok','batch_ok'))
assert all(after[k]['calls']==0 for k in ('tiny','get_plain','put_plain','foreign'))
assert sha(w/'baseline')==read(w/'before-link.json')['probe_sha256']
assert sha(e/w.name/'probe.cpp')==read(w/'before-link.json')['probe_source']
assert sha(e/w.name/'probe.cpp')==read(w/'link.json')['sources'][str((e/w.name/'probe.cpp').relative_to(root))]
