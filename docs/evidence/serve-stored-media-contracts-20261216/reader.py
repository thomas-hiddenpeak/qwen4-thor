from copy import deepcopy
from pathlib import Path
import json,subprocess,sys
w=Path(__file__).resolve().parent
root=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(root/'tools/examples'))
import chat_client as c
cases=json.loads((w/'cases.json').read_bytes())
def recover(case):
    pages=deepcopy(case['pages'])
    try:
        messages=c.restore_stored_messages('media',pages)
        assert messages==case['messages']
        return True
    except c.ProtocolError:return False
    finally:assert pages==case['pages']
python={k:recover(v)for k,v in cases.items()}
node=json.loads(subprocess.check_output(['node',w/'reader.mjs',root]))
native={k:v['native']=='accept' for k,v in cases.items()}
assert python==node
diff=[k for k in native if python[k]!=native[k]]
(w/(sys.argv[2]+'.json')).write_text(json.dumps(dict(python=python,node=node,diff=diff),indent=2))
print(sys.argv[2],len(diff),'different',len([x for x in diff if native[x]]),'false rejections',diff[:8])
