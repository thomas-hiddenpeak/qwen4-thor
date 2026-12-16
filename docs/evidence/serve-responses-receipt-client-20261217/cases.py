"""Use the retained Thor wire bytes, never contact the endpoint."""
import gzip
import json
from pathlib import Path


def capture():
    path = Path(__file__).resolve().parents[1] / 'serve-responses-creation-receipt-20261217/observation.json.gz'
    business = json.loads(gzip.decompress(path.read_bytes()))['after']['business']
    requests = {r['name']: r for r in business['requests']}
    wire = business['wire']
    assert business['status'] == 'PASS'
    return dict(caps=json.loads(wire['capabilities']), ids=business['ids'], wire=wire,
                bg=json.loads(requests['background-0']['body']),
                stream=json.loads(requests['sse-0']['body']))


def cases():
    data = capture()
    wire = data['wire']
    bg = data['bg']
    stream = data['stream']
    rows = []
    def add(name, source, outcome, *, status=200, request=bg, **extra):
        rows.append(dict(name=name, request=request, raw=wire[source], status=status, outcome=outcome,
                         key='receipt-node' if request is stream else 'receipt-python', **extra))
    add('completed', 'background-explicit', 'completed')
    add('sse', 'sse-explicit', 'completed', request=stream)
    add('queued', 'background-0', 'queued')
    add('working', 'poll-0', 'in_progress')
    add('missing', 'missing', 409, status=409)
    add('removed', 'removed-lookup', 404, status=404)
    add('unavailable', 'missing', 503, status=503)
    add('mismatch', 'background-explicit', 'invalid', expected=data['ids']['sse'])
    add('stream-mismatch', 'sse-explicit', 'invalid', request=stream, expected=data['ids']['background'])
    add('truncated', 'sse-explicit', 'invalid', request=stream)
    rows[-1]['raw'] = rows[-1]['raw'].split('event: response.completed')[0]
    assert 'response.completed' not in rows[-1]['raw']
    add('wrong-model', 'background-explicit', 'invalid')
    rows[-1]['raw'] = json.dumps(dict(json.loads(rows[-1]['raw']), model='foreign'))
    add('no-store', 'background-explicit', 'invalid')
    rows[-1]['raw'] = json.dumps(dict(json.loads(rows[-1]['raw']), store=False))
    add('selector', 'background-explicit', 'completed', selector=True)
    add('omitted-stream', 'removed-lookup', 404, request={'input':'Q'}, status=404)
    return dict(rows=rows, capabilities=data['caps'], ids=data['ids'])
