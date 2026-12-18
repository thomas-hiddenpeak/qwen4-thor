"""Check selected jobs without running unrelated contract or service tests."""
import json
from pathlib import Path

here = Path(__file__).resolve().parent
before = json.loads((here/'before.json').read_bytes())
after = json.loads((here/'after.json').read_bytes())
compare = ('python3','-IB','tools/serve_responses/receipt_shapes.py','--check')
vectors = ('python3','-IB','tools/ci/selected_unit.py','tools/serve_responses/test_receipt_shapes.py')
expected = {
    'docs/serve-application-v1.schema.json': {compare},
    'tools/serve_responses/receipt_shapes.py': {compare},
    'tools/serve_responses/stream_client.py': {compare},
    'tools/serve_responses/stream_client.mjs': {compare},
    'tests/fixtures/responses_items/sdk_vectors.json': {vectors},
    'docs/STATUS.md': set(),
    'src/server/responses_item_shape.cpp': set(),
}
assert before.keys() == after.keys() == expected.keys()
for path, extra in expected.items():
    jobs, risk = before[path]
    updated, levels = after[path]
    assert risk == levels
    original = set(map(tuple,jobs))
    assert not (extra & original)
    assert set(map(tuple,updated)) == original | extra
    assert len(updated) == len(original) + len(extra)
for log, count in [('policy.txt',35),('drift.txt',1)]:
    text = (here/log).read_text()
    assert f'Ran {count} test' in text and text.rstrip().endswith('OK')
print('PASS 7 selections, monotone checks, unchanged risk, 35 policy tests, drift guard rechecked')
