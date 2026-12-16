"""Reuse the saved six-event cancellation stream, varying only its final lookup."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

WIRE = Path(__file__).resolve().parent.parent / 'serve-durable-response-cancel-20261217/wire.json.gz'


def cases():
    with gzip.open(WIRE) as f:
        record = json.load(f)
    wire = record['responses']
    body, saved = record['inputs']['active'], json.loads(wire['stored'])
    events = [json.loads(s[6:]) for s in wire['replay'].splitlines() if s.startswith('data: ')]
    assert [e['sequence_number'] for e in events] == list(range(6))
    assert events[-1]['delta'] == saved['output'][0]['content'][0]['text'] == '1'
    assert saved['status'] == 'cancelled' and saved['id'] == events[0]['response']['id']
    assert body['stream'] and body['background'] and body['store']

    def row(name, raw, expected, *, status=200):
        return dict(name=name, id=saved['id'], body=body, replay=wire['replay'],
                    status=status, raw=raw, expected=expected)

    yield row('thor', wire['stored'], 'cancelled')
    yield row('foreign', wire['foreign'], 404, status=404)
    yield row('pressure', wire['limited-get'], 503, status=503)
    for name, patch in (
        ('text', {'content': [dict(saved['output'][0]['content'][0], text='21')]}),
        ('later', {'content': [dict(saved['output'][0]['content'][0], text='1\n2')]}),
        ('open', {'status': 'in_progress'}), ('closed', {'status': 'completed'}),
        ('status', {'status': 'failed'}), ('item', {'id': 'msg_wrong'}),
        ('speaker', {'agent': {'agent_name': 'reader'}}), ('role', {'role': 'user'}),
        ('part', {'content': []}), ('kind', {'content': [{'type': 'refusal', 'refusal': '1'}]}),
    ):
        changed = deepcopy(saved)
        changed['output'][0].update(patch)
        expected = 'cancelled' if name in ('later', 'open', 'closed') else 'invalid'
        yield row(name, json.dumps(changed), expected)
    for name, value in [('output', []), ('id', 'resp_wrong'), ('model', 'other'),
                        ('background', False), ('store', False), ('metadata', {'key': 'other'}),
                        ('max_output_tokens', 500), ('temperature', 1)]:
        yield row(name, json.dumps({**saved, name: value}), 'invalid')
