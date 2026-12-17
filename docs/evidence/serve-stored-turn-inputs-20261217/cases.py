"""Original and conflicting requests against two same-ID records and a real tool exchange."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p/'.git').exists())
STAGES = ROOT / 'docs/evidence'


def read(stage, file):
    with gzip.open(STAGES/stage/(file+'.json.gz')) as f:
        return json.load(f)


def cases():
    stage = 'serve-chat-history-guard-20261217'
    wire = read(stage, 'wire')
    records = {row['name']: row for row in read(stage, 'requests')}
    mixed = read('serve-chat-mixed-history-20261212', 'http')
    rows = {}
    for k in ('a', 'b'):
        rows[k] = (json.loads(wire['create-'+k+'.request']), wire['detail-'+k+'.wire'],
                   [wire[p+k+'.wire'] for p in ('first-', 'last-')],
                   records['detail-'+k]['history'][0])
    assert rows['a'][0]['request_id'] == rows['b'][0]['request_id'] and rows['a'][3] != rows['b'][3]
    # The earlier real tool history predates tags. Add a synthetic one consistently.
    rows['tool'] = (mixed[1]['request'], mixed[1]['body'], [r['body'] for r in mixed[3:5]], 'd'*32)
    result = {}

    def add(name, key, expected='ok', *, request=None, edit=None, swap=False):
        source, detail, pages, tag = rows[key]
        body = deepcopy(request if request is not None else source)
        if edit:
            edit(body['messages'])
        result[name] = dict(id=json.loads(detail)['id'], request=body,
                            answer=json.loads(detail)['choices'][0]['message']['content'],
                            size=1 if key != 'tool' else 4, tag=tag, wire=[detail,*pages],
                            original=source['messages'], swap=swap, outcome=expected)

    add('a', 'a')
    add('b', 'b')
    add('same-id-different-input', 'b', 'mismatch', request=rows['a'][0])
    add('earlier-id', 'a', 'mismatch', request=rows['b'][0])
    add('changed-during-request', 'a', swap=True)
    add('different-before-request', 'b', 'mismatch', request=rows['a'][0], swap=True)
    add('tool-dialogue', 'tool')
    add('nullable-name', 'tool', edit=lambda m:m[0].update(name=None))
    add('omitted-content', 'tool', edit=lambda m:m[3].pop('content'))
    add('redundant-refusal', 'tool', edit=lambda m:m[1].update(refusal='No writes.'))
    add('role', 'a', 'mismatch', edit=lambda m:m[0].update(role='developer'))
    add('message-order', 'a', 'mismatch', edit=lambda m:m.reverse())
    add('different-name', 'tool', 'mismatch', edit=lambda m:m[0].update(name='other'))
    add('different-argument', 'tool', 'mismatch', edit=lambda m:m[3]['tool_calls'][0]['function'].update(arguments='{"other":1}'))
    add('different-tool-value', 'tool', 'mismatch', edit=lambda m:m[4].update(content='{"revision":763}'))
    add('different-refusal', 'tool', 'mismatch', edit=lambda m:m[1]['content'][1].update(refusal='Yes '))
    add('different-explanation', 'tool', 'mismatch', edit=lambda m:m[1].update(refusal='No reads.'))
    add('missing-last-message', 'tool', 'mismatch', edit=lambda m:m.append(dict(role='user', content='Confirm.')))
    return result
