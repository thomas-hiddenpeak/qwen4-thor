"""Read the pinned JSON and SSE replies, requiring the exact original requests."""
from base64 import b64decode
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from contract import read
import business


def replay(name, model):
    rows = read(HERE/(name+'http.json.gz'))['exchanges']
    events = iter(rows)

    def exchange(label, path, request, status=200):
        row = next(events)
        assert row['name'] == label and row['path'] == path and row['status'] == status
        raw = b64decode(row['request'], validate=True)
        wire = b64decode(row['response'], validate=True)
        assert sha256(raw).hexdigest() == row['request_sha256']
        assert sha256(wire).hexdigest() == row['wire_sha256']
        assert raw == business.encode(request)
        if status == 400:
            assert row['media'].startswith('application/json')
            return json.loads(wire)
        return business.read_reply(request, wire, row['media'])

    action = business.diagnostics if name else business.workflow
    data = action(exchange, model, ROOT)
    assert next(events, None) is None
    return dict(data, requests=len(rows))


if __name__ == '__main__':
    data = replay('first-', 'qwen3.8-flash-next')
    assert replay('second-', 'qwen3.8-flash-next') == data
    assert len(data['errors']) == 3 and data['requests'] == 5
    print('replayed first five responses through the corrected read', data['pending'][-1])
    real = (ROOT/'docs/MODEL.md').read_text().splitlines()
    assert sum(t.startswith('| hidden_size |') for t in real) == 2
    for values in ([], ['| hidden_size | 1 |', '| hidden_size | 2 |']):
        try:
            business.overview(['## 总览', *values, '## Vision', '| hidden_size | 1152 |'])
        except ValueError:
            continue
        raise AssertionError('missing or ambiguous model entry')
    print('PASS missing or duplicate rows rejected')
