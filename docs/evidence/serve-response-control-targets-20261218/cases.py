"""Build the in-memory transport replies from committed Thor evidence."""
import gzip
from hashlib import sha256
import json
from pathlib import Path


def fixtures():
    root = next(p for p in Path(__file__).resolve().parents if (p/'docs/evidence').is_dir())
    stage = root/'docs/evidence/serve-responses-creation-receipt-20261217'
    path = stage/'observation.json.gz'
    raw = path.read_bytes()
    receipt = json.loads((stage/'change-validation.json').read_bytes())
    assert sha256(raw).hexdigest()==receipt['artifacts'][str(path.relative_to(root))]
    business = json.loads(gzip.decompress(raw))['after']['business']
    assert business['status']=='PASS'
    requests = {r['name']:r for r in business['requests']}
    wire = business['wire']
    rows = []
    for name in ('recover', 'stream', 'retrieve', 'project', 'cancel'):
        kind = 'sse' if name=='stream' else 'background'
        target = kind+('-explicit' if name in ('recover', 'stream') else '-detail')
        rows.append(dict(name=name, body=json.loads(requests[kind+'-0']['body']),
                         response_id=business['ids'][kind], raw=wire[target]))
    return dict(rows=rows, capabilities=json.loads(wire['capabilities']))
