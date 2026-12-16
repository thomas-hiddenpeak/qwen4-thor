from pathlib import Path
import sys
w=Path(__file__).resolve().parent
sys.path.insert(0,str(w.parents[1]))
from tools.serve_protocol.cases import cases
ids=[r["id"] for r in cases() if r["id"].startswith(("schema-v2-","strict-","legacy-strict-","legacy-parallel-strict","none-ignores-argument","output-schema-","json-nullable","xml-nullable","json-with-tools","legacy-json-none"))]
assert len(ids) > 35
p=w/'selection.txt'
if not p.exists(): p.write_text(''.join(x+'\n' for x in ids))
assert p.read_text().splitlines()==ids
print(len(ids))
