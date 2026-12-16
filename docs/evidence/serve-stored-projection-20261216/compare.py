"""Read the same raw pages through the application, bundle and SDK helper contracts."""
from pathlib import Path
import sys, json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from samples import ROOT,samples
sys.path.insert(0,str(ROOT))
from tools.serve_protocol.test_stored_history import StoredMessageProjection as Check
from tools.serve_protocol.check_contract import strict_json

Check.setUpClass()
observed={}
for name, page, expected in samples():
    raw = json.dumps(page)
    item = strict_json(raw)
    observed[name] = dict(expected=expected)
    for group, checks in [('plain',Check.validators), ('companion',Check.companions)]:
        verdicts = {k:v.is_valid(item) for k,v in checks.items()}
        assert len(set(verdicts.values())) == 1, (name,group,verdicts)
        observed[name][group] = next(iter(verdicts.values()))
    assert item == strict_json(raw), name
with Path(sys.argv[1]).open('x') as f:
    json.dump(observed,f)
print(len(observed),sum(r['expected'] for r in observed.values()))
for group in ['plain','companion']:
    print(group, [k for k,r in observed.items() if r[group]!=r['expected']])
