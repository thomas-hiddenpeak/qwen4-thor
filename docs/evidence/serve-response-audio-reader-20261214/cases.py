"""Native PCM, suffix, budget and cancellation fixtures. No new speech synthesis."""
import base64
import gzip
import hashlib
import json
from copy import deepcopy
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ARCHIVE = HERE.parent / 'serve-responses-audio-20261212'
REQUEST = {'q4t_audio': {'format': 'pcm16', 'voice': 'Ryan'}}


def original():
    return json.loads(gzip.decompress((ARCHIVE / 'wire.json.gz').read_bytes()))


def events(wire):
    return [json.loads(line[6:]) for line in wire.splitlines() if line.startswith('data: {')]


def cases():
    wire = original()
    full = events(wire['replay'])
    assert events(wire['suffix']) == full[9:]
    assert full[-1]['response'] == json.loads(wire['stored'])
    assert [x['sequence_number'] for x in full] == list(range(24))
    output = {}

    def add(name, source='replay', resource='stored', valid=False, lookup=False):
        stream = events(wire[source]) if source else []
        item = stream[-1]['response'] if stream and not lookup else json.loads(wire[resource])
        output[name] = dict(events=stream, resource=item, valid=valid,
                            lookup=lookup, start=8 if source == 'suffix' else None)
        return stream, item

    add('full', valid=True)
    add('suffix', 'suffix', valid=True)
    for source in ('stored', 'nonstream', 'budget', 'cancelled'):
        add(source, None, source, valid=True)
    add('cancel-replay', 'cancel-replay', 'cancelled', True, True)
    add('cancel-prefix', 'cancel-prefix', 'cancel', True, True)
    prefix, _ = add('partial-lookup', valid=True, lookup=True)
    del prefix[10:]
    _, tool = add('tool-only', None, valid=True)
    del tool['q4t_audio']
    tool['output'] = [dict(type='function_call', name='lookup', arguments='{}')]
    _, refused = add('refusal', None, valid=True)
    refused['output'][0]['content'] = [dict(type='refusal', refusal=refused['q4t_audio']['transcript'])]
    _, split = add('split-text', None, valid=True)
    split['output'][0]['content'] = [dict(type='output_text', text=t) for t in ('Hello, ', 'world.')]
    split['output'].extend([dict(type='reasoning'), dict(type='message', agent='child', content=[])])
    _, absent = add('missing', None)
    del absent['q4t_audio']
    for field, bad in [('sample_rate_hz', 16000), ('channels', True), ('format', 'wav'),
                       ('transcript', 'different'), ('data', 'AA@@'), ('sha256', '0' * 64)]:
        _, bad_record = add('bad-' + field, None)
        bad_record['q4t_audio'][field] = bad
    for name, pcm, encoded in [('odd-pcm', b'\x01', 'AQ=='), ('pad-bits', b'\x00\x00', 'AAB='),
                               ('empty', b'', '')]:
        assert base64.b64decode(encoded, validate=True) == pcm
        _, bad_record = add(name, None)
        bad_record['q4t_audio'].update(data=encoded, sha256=hashlib.sha256(pcm).hexdigest())
    _, bad = add('wrong-answer')
    bad['output'][0]['content'][0]['text'] = 'other'
    _, bad = add('cancelled-with-audio', None, 'cancelled')
    bad['q4t_audio'] = deepcopy(split['q4t_audio'])
    _, bad = add('tool-with-audio', None)
    bad['output'] = tool['output']
    for name, index in [('bad-waveform', 10), ('partial-corrupt', 8),
                        ('transcript-change', 18), ('reordered', 17), ('duplicate', 17),
                        ('missing-terminator', 19), ('empty-delta', 9), ('lost-waveform', 10)]:
        stream, _ = add(name, lookup=name == 'partial-corrupt')
        if name == 'reordered':
            stream[index], stream[index + 1] = stream[index + 1], stream[index]
        elif name == 'duplicate':
            stream.insert(index, deepcopy(stream[index]))
        elif name in ('lost-waveform', 'missing-terminator'):
            stream.pop(index)
        else:
            stream[index]['delta'] = '' if name == 'empty-delta' else 'AA=='
            if name == 'partial-corrupt':
                del stream[10:]
        for n, event in enumerate(stream):
            event['sequence_number'] = n
    suffix, _ = add('altered-suffix', 'suffix')
    suffix[0]['delta'] = 'AAAA'
    stream, _ = add('no-speech-events')
    del stream[8:20]
    for n, event in enumerate(stream):
        event['sequence_number'] = n
    stream, _ = add('digest-on-stream')
    stream[-1]['response']['q4t_audio']['sha256'] = 'f' * 64
    return output
