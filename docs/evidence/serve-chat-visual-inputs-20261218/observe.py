"""Compare public validators and both local readers against the CPU probe."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path[:0] = [str(here),str(root)]
from cases import ID, examples, page
from tools.ci.selected_unit import schema_versions_match
from tools.serve_protocol.check_contract import load_validators
from tools.serve_chat_storage.python_client import stored_messages_validator
from tools.examples.chat_client import ProtocolError, restore_stored_messages

assert schema_versions_match()
out = Path(sys.argv[1]).resolve()
assert (root/'build').resolve() in out.parents and not out.exists()
inputs = list(examples())
bodies = [dict(messages=[dict(role='user',content=[p])]) for _,p,_ in inputs]
pages = {key:page(part) for key,part,_ in inputs}
if len(sys.argv)==3:
    probe = Path(sys.argv[2])
    assert sha256(probe.read_bytes()).hexdigest() == json.loads((here/'probe-link.json').read_bytes())['binary']
    wire = ''.join(json.dumps(v,ensure_ascii=False)+'\n' for v in bodies)
    native = subprocess.check_output([probe],input=wire,text=True,timeout=20).splitlines()
    node = json.loads(subprocess.check_output(['node',here/'node.mjs'],
        input=json.dumps(dict(completion=ID,cases=pages)).encode(),timeout=20,cwd=root))
else:
    native = node = None
checks = load_validators()
stored = stored_messages_validator()
result = {}
for i,(key,part,valid) in enumerate(inputs):
    body = bodies[i]
    entry = dict(expected=valid,chat=checks['chat'].is_valid(body),
                 preflight=checks['preflight'].is_valid(dict(request=body)),
                 page=stored.is_valid(pages[key]))
    if native is not None:
        try:
            restore_stored_messages(ID,[deepcopy(pages[key])],expected_count=1)
            restored = True
        except ProtocolError:
            restored = False
        entry.update(native=native[i],node=node[key] is True,python=restored)
    result[key]=entry
assert len(result)==len(inputs)
out.write_text(json.dumps(result,indent=2)+'\n')
for field in entry:
    print(field,len(result),[k for k,v in result.items()
           if (v[field]=='ok' if field=='native' else v[field])!=v['expected']])
