"""Mutate one field of a captured Chat answer or one SSE function argument."""
import contextlib
from copy import deepcopy
import gzip
import io
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-chat-structured-receipt-20261215'


def cases():
    for name in ('tool', 'final', 'features'):
        body = json.loads((PRIOR / (name + '.request.json')).read_bytes())
        wire = gzip.decompress((PRIOR / (name + '.wire.gz')).read_bytes()).decode()
        mime = 'text/event-stream' if body['stream'] else 'application/json'

        def row(label, raw, expected='invalid', request=body):
            assert raw != wire or expected == 'ok'
            return dict(label=name+'_'+label, raw=raw, body=request, mime=mime, expected=expected)

        yield row('original', wire, 'ok')
        if name == 'tool':
            def fragment(before, after, index=0):
                token = '"arguments":' + json.dumps(before)
                start = wire.index(token, index)
                return wire[:start] + '"arguments":' + json.dumps(after) + wire[start+len(token):]
            assert wire.count('"arguments":"6"') == 1
            for label, replacement in [('other_count', '7'), ('near_integer', '6.00000000000000001'),
                                       ('extra_key', '6,"extra":null'), ('equivalent', '6.0')]:
                yield row(label, fragment('6', replacement), 'ok' if label == 'equivalent' else 'invalid')
            yield row('start', fragment('1', '2'))
            yield row('path', fragment('ODE', 'ABC'))
            yield row('short', fragment('ODE', 'AB'))
            for value in (6, 7):
                copy = deepcopy(body)
                field = copy['tools'][0]['function']['parameters']['$defs']['read']['properties']['line_count']
                field.pop('maximum')
                field.pop('minimum')
                yield row('multiple_'+str(value), fragment('6', str(value)),
                          'ok' if value == 6 else 'invalid', copy)
            continue
        envelope = json.loads(wire)
        value = json.loads(envelope['choices'][0]['message']['content'])
        if name == 'final':
            changes = dict(count={'requested_line_count':17}, boolean={'requested_line_count':True},
                           string={'requested_line_count':'16'}, empty={'title':''},
                           enum={'note':'unknown'}, citation={'citation':'[docs/MODEL.md:L1-L17]'},
                           permitted={'note':'read'})
        else:
            changes = dict(rounding={'exact':9007199254740992}, enum={'recorded_at':'2024-03-01T12:00:00Z'},
                           pattern={'note':'wrong'}, leaf={'node':dict(label='leaf', children=[value['node']])},
                           nested_missing={'node':dict(label='leaf', children=[{}])},
                           nested_value={'node':dict(label='leaf', children=[dict(label='x',children=[])])},
                           nested_extra={'node':dict(value['node'], extra=1)},
                           too_many={'node':dict(label='leaf',children=[value['node']]*2)})
        for label, delta in changes.items():
            altered = deepcopy(envelope)
            altered['choices'][0]['message']['content'] = json.dumps(dict(value, **delta))
            yield row(label, json.dumps(altered), 'ok' if label in ('permitted','leaf') else 'invalid')


if __name__ == '__main__':
    if sys.argv[1] == '--fixtures':
        print(json.dumps(list(cases())))
    else:
        sys.argv.append('--fixtures')
        with contextlib.redirect_stdout(io.StringIO()):
            prior = runpy.run_path(str(PRIOR / 'replay.py'))
        run = prior['replay']
        assert Path(prior['chat'].__file__).parent == Path(sys.argv[1]).resolve()
        rows = prior['rows'] if '--previous' in sys.argv else cases()
        print(json.dumps({r['label']: run(r) for r in rows}, indent=2))
