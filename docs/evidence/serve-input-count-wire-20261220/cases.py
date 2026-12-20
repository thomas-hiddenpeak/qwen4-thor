"""Fixed device replies and targeted edits for the two selectors."""
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
COUNT = HERE.parent/'serve-input-tokens-business-20261110/business-02'
WINDOW = HERE.parent/'serve-compact-retained-20261220/https.json.gz'


def cases():
    wire = json.load(gzip.open(WINDOW))['wire']
    task = dict(input='Compute 17 + 25. Reply only with the decimal number.')
    empty, text = [(COUNT/f'default-{name}.wire').read_text() for name in ('empty', 'task')]
    assert json.loads(empty) == dict(object='response.input_tokens', input_tokens=47)
    assert json.loads(text) == dict(object='response.input_tokens', input_tokens=68)
    rows = []
    for mode in ('standard', 'beta'):
        for path in ('input_tokens', 'compact'):
            compact = path == 'compact'
            body = json.loads(wire[mode+'.request']) if compact else task
            raw = wire[mode+'.wire'] if compact else text
            assert not compact or json.loads(raw)['object'] == 'response.compaction'

            def add(label, want='reject', reply=raw, request=body, code=200, control=False, **headers):
                rows.append(dict(name='/'.join([mode, path, label]), beta=mode == 'beta', path=path,
                                 control=control, request=request, code=code, headers=headers, raw=reply, want=want))

            add('original', 'window' if compact else 68)
            add('partial', code=206)
            add('range', **{'content-range': 'bytes 0-5/100'})
            add('short', reply=raw[:-1])
            add('length', **{'content-length': str(len(raw.encode())+1)})
            add('media', **{'content-type': 'text/plain'})
            add('redirect', '307', code=307, location='/v1/responses/other')
            for code in (401, 429, 503):
                add(str(code), str(code), reply='{"error":{"code":"fixture"}}', code=code)
            add('disconnect', 'lost', code=0)
            if compact:
                add('duplicate', reply=raw[:-1] + r',"obj\u0065ct":"response.compaction"}')
                add('old-options', '401', reply='{"error":{"code":"fixture"}}', code=401, control=True)
                continue
            add('empty', 47, empty, {})
            add('missing', reply='{"object":"response.input_tokens"}')
            add('other', reply=raw.replace('response.input_tokens', 'response'))
            add('extra', reply=raw[:-1] + ',"usage":{}}')
            for label, token in [('zero', '0'), ('exact', '6.80e1'), ('unsafe', '9007199254740992'),
                                 ('negative', '-1'), ('type', 'true'), ('string', '"68"'),
                                 ('duplicate', r'1,"input\u005ftokens":68'), ('precision', '68.0000000000000001')]:
                altered = raw.replace(':68}', ':' + token + '}')
                assert altered != raw
                add(label, {'zero': 0, 'exact': 68}.get(label, 'reject'), altered)
                if label in ('duplicate', 'precision'):
                    add('decoded-'+label, 68, altered, control=True)
            add('decoded-partial', 68, code=206, control=True)
    assert len({row['name'] for row in rows}) == len(rows)
    return rows
