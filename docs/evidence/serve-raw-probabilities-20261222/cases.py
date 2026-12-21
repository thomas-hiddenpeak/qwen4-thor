"""Vary one caller-visible probability field at a time in the stored '42' answer."""
from copy import deepcopy
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORIGIN = HERE.parent/'serve-responses-business-20261109/business-01'
SELECT = ['message.output_text.logprobs']


def originals():
    raw = (ORIGIN/'probabilities-get.wire').read_bytes()
    assert raw == (ORIGIN/'probabilities.wire').read_bytes()
    body = json.loads(raw)
    request = json.loads((ORIGIN/'probabilities.request.json').read_bytes())['request']
    wire = (ORIGIN/'probabilities-replay.wire').read_bytes()
    frames = [json.loads(s[6:]) for s in wire.splitlines() if s.startswith(b'data: ')]
    assert request['include'] == SELECT and request['top_logprobs'] == 2
    assert [r['sequence_number'] for r in frames] == list(range(10))
    assert frames[-1]['response'] == body and body['output'][0]['content'][0]['text'] == '42'
    return request, body, frames


def changes():
    yield 'baseline', None, True
    for prefix in ('token','candidate'):
        for label, token, valid in [
            ('zero','0',True), ('signed','-0.0',True), ('small','-1e-300',True),
            ('tiny','-1e-400',False), ('positive','1e-400',False), ('large','0.01',False),
            ('overflow','-1e400',False), ('string','"-0.5"',False), ('false','false',False),
            ('whole-byte','52.0',True), ('exponent-byte','520e-1',True), ('zero-byte','0',True),
            ('rounded-byte','52.0000000000000001',False), ('tiny-byte','1e-400',False),
            ('string-byte','"52"',False), ('false-byte','false',False), ('large-byte','256',False)]:
            yield prefix+'-'+label, token, valid


def edit(rows, kind, token):
    if not rows or token is None:
        return
    row = rows[0]
    if kind.startswith('candidate-'):
        row = row['top_logprobs'][0]
    if kind.endswith('-byte'):
        if 'bytes' in row:
            assert row['bytes'] == [52]
            row['bytes'][0] = '__number__'
    else:
        row['logprob'] = '__number__'


def cases(legacy=False):
    request, body, frames = originals()
    if not legacy:
        # The legacy producer omitted tool_choice before stored reads required its echo.
        for frame in frames:
            if 'response' in frame:
                assert 'tool_choice' not in frame['response']
                frame['response']['tool_choice'] = 'auto'
    for kind, token, valid in changes():
        data = deepcopy(frames)
        for i in (4,6,7,8,9):
            event = data[i]
            part = (event if i < 7 else event['part'] if i == 7 else
                    event['item']['content'][0] if i == 8 else event['response']['output'][0]['content'][0])
            edit(part['logprobs'],kind,token)

        def encode(obj):
            return json.dumps(obj,separators=(',',':')).replace('"__number__"', token or 'null')

        for beta in (False,True):
            for mode in ('get','stream','resume','lookup'):
                flow = dict(get=[],stream=data,resume=data[9:],lookup=data[:4])[mode]
                wire = ''.join('event: '+e['type']+'\r\ndata: '+encode(e)+'\r\n\r\n' for e in flow)
                name = '/'.join((kind,'beta' if beta else 'ordinary',mode))
                yield name, dict(body=dict(request,stream=True,store=True),id=body['id'],mode=mode,
                                 after=8 if mode=='resume' else None,beta=beta,include=SELECT,
                                 wire=wire,saved=encode(data[-1]['response']),valid=valid)
