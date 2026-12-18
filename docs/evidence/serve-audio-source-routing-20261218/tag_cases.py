"""A real stored reply plus one source substitution per control."""
import base64
import copy
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
AUDIO = HERE.parents[2] / 'tests/fixtures/file_audio'
VALID = {'native', 'untagged', 'v22', 'v23-large', 'chain'}
GUARDS = {'adts', 'raw-flac'}


def cases():
    raw = json.loads(gzip.decompress((HERE / 'raw.json.gz').read_bytes()))
    data = {k: json.loads(v) for k, v in raw.items()}
    msg = data['spoken.request']['messages']
    original = data['stored.wire']
    assert original['data'][0]['content_parts'] == msg[0]['content']
    rows = [dict(label='native', status=200, wire=original, messages=msg)]
    tagged = base64.b64decode(msg[0]['content'][1]['input_audio']['data'], validate=True)
    assert tagged.startswith(b'ID3\x04\0\x10') and tagged[26:29] == b'3DI'
    v4 = tagged[:36]
    raw = tagged[36:]
    assert raw[0] == 255
    v22 = b'ID3\2\0\0\0\0\0\1X'
    v23 = b'ID3\3\0\0\0\0\2\0' + raw[:256]
    flac = (AUDIO/'tone.flac').read_bytes()
    adts = (AUDIO/'tone.aac').read_bytes()
    for label, src in {
        'untagged':raw, 'v22':v22+raw, 'v23-large':v23+raw, 'chain':v22+v23+tagged,
        'adts':adts, 'raw-flac':flac, 'tag-aac':v4+adts, 'tag-flac':v23+flac,
        'body-only':v23, 'no-marker':v22+b'not an MPEG stream', 'missing-footer':v4[:26]+raw,
        'mismatched-footer':v4[:-1]+b'X'+raw, 'size-bit':v4[:6]+b'\x80'+v4[7:]+raw,
        'unknown-major':v4[:3]+b'\x05'+v4[4:]+raw, 'invalid-revision':v4[:4]+b'\xff'+v4[5:]+raw,
        'reserved-flags':v22[:5]+b'\x01'+v22[6:]+raw, 'truncated':v23[:16],
        'too-many-tags':v22*4097+raw
    }.items():
        wire, messages = copy.deepcopy((original, msg))
        encoded = base64.b64encode(src).decode()
        for parts in (messages[0]['content'],wire['data'][0]['content_parts']):
            parts[1]['input_audio']['data'] = encoded
        rows.append(dict(label=label, status=200, wire=wire, messages=messages))
    rows.append(dict(label='foreign', status=404, wire=data['foreign.wire']))
    return dict(id=data['spoken.wire']['id'], rows=rows)
