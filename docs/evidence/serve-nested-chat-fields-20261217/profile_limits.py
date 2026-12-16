"""Check all eight stored native resource decisions through the public schema."""
from pathlib import Path
import sys,json,hashlib
w=Path(__file__).resolve().parent
sys.path.insert(0,str(w.parents[1]))
sys.path.insert(0,str(w))
from bounds import examples,encode
from tools.serve_protocol.check_contract import load_validators,strict_json
obs=json.loads((w/'bounds.json').read_bytes())
routes=load_validators()
proof={}
for name,node in examples():
    text=encode(node)
    body=strict_json(text)
    row=obs[name]
    assert row['sha']==hashlib.sha256(text.encode()).hexdigest()
    wanted=name.endswith('-limit')
    assert wanted==row['native']['accepted']==(row['companion'] is None)
    value=routes['chat'].is_valid(body)
    proof[name]=value
    print(name,value,flush=True)
    assert value==wanted
assert len(proof)==8
(w/'profile-limits.json').open('x').write(json.dumps(proof))
