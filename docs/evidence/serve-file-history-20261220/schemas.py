"""Compare the same submitted file pages under application and bundled OpenAPI."""
from copy import deepcopy
import json
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / 'docs/evidence/serve-history-attachments-20261220'))
import contracts

contracts.BASE = '7266b7aedfc90ae2ee8379aa4051fc63dd9eb624'


def samples(data):
    for source, rows in data.items():
        for key in ['items', 'raw', 'refs']:
            yield source + '-' + key, rows[key]
        for label, control in rows['after']['controls'].items():
            yield source + '-' + label, [control['request']]
    item = data['upload']['items'][2]
    yield 'combo', [dict(item, content=item['content']+data['image']['items'][2]['content'][1:])]
    yield 'bad_status', [dict(item, status='invalid')]
    yield 'bad_role', [dict(item, role='user')]


contracts.cases = samples
history = json.loads(Path(sys.argv[1]).read_bytes())
copy = deepcopy(history)
print(json.dumps({s: contracts.run(history, s) for s in ('before', 'after')}))
assert copy == history
