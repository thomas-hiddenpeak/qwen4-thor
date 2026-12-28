"""Reuse the actual recording and project requests without synthesizing speech."""
from copy import deepcopy
from hashlib import sha256
import base64
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
CONTROL = HERE.parent/'serve-stream-options-20261228'
SOURCE = runpy.run_path(str(CONTROL/'cases.py'))
AUDIO = runpy.run_path(str(HERE.parent/'serve-response-audio-reader-20261214'/'cases.py'))
VERSIONS = SOURCE['VERSIONS']


def operations():
    """Vary speech opt-in and the presence of a tool-only audio receipt."""
    samples = {}
    for name, row in SOURCE['cases']().items():
        if row['label'] != 'off':
            continue
        samples[name] = row
        samples[name.replace('/off/', '/null/')] = dict(
            row, body=dict(row['body'], q4t_audio=None), valid=False)
        if name.startswith('function/') and row['route'] == 'get':
            # The original tool call is followed by a spoken-eligible
            # message. Project a tool-only copy for both controls.
            tool = json.loads(row['saved'])
            assert [v['type'] for v in tool['output']] == ['function_call', 'message']
            tool['output'] = tool['output'][:1]
            opt_in = dict(row, saved=json.dumps(tool), body=dict(row['body'], **AUDIO['REQUEST']))
            samples[name.replace('/off/', '/opt-in/')] = opt_in
            saved = dict(tool, q4t_audio=None)
            samples[name.replace('/off/', '/null-receipt/')] = dict(
                opt_in, saved=json.dumps(saved), invalid_receipt=True, valid=False)
    return samples


def recordings():
    original = AUDIO['original']()
    rows = AUDIO['cases']()
    samples = {}
    receipt = rows['stored']['resource']['q4t_audio']
    pcm = base64.b64decode(receipt['data'], validate=True)
    assert len(pcm) == 72960 and sha256(pcm).hexdigest() == receipt['sha256']

    def add(name, case, invalid=None, *, events=None, body=None):
        row = rows[case]
        if events is None and row['events']:
            raw = original['replay' if case == 'full' else case]
        elif events:
            raw = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in events)
        else:
            raw = original[case]
        item = row['resource']
        for beta in (False, True):
            key = name + ('/beta' if beta else '/ordinary')
            samples[key] = dict(id=item['id'], wire=raw, stream=bool(row['events']),
                                after=row['start'], status=item['status'], beta=beta,
                                body=body or AUDIO['REQUEST'], invalid=invalid,
                                lookup=original['cancelled'] if case == 'cancel-replay' else original['stored'],
                                digest=item.get('q4t_audio', {}).get('sha256'))

    for name in ('full', 'suffix', 'stored', 'nonstream', 'budget', 'cancelled', 'cancel-replay'):
        add(name, name)
    full = rows['full']['events']
    assert len(full) == 24 and full[18]['type'] == 'response.audio.transcript.delta'
    streaming = dict(AUDIO['REQUEST'], stream=True)
    add('strict-full', 'full', body=streaming)
    add('strict-suffix', 'suffix', body=streaming)
    add('strict-eof', 'full', events=full[:9], body=streaming)
    add('empty-parent', 'full', 'parent',
        events=[*full[:3], dict(full[8], sequence_number=3)], body=streaming)
    for off in (8, 11, 18, 19):
        add('eof-'+str(off), 'full', events=full[:off])
    start = deepcopy(full[:1])
    start[0]['response']['q4t_audio'] = None
    add('early-receipt', 'full', 'progress', events=start)
    early = deepcopy(full[:9])
    early[7], early[8] = early[8], early[7]
    for i, event in enumerate(early):
        event['sequence_number'] = i
    add('early-pcm', 'full', 'order', events=early)
    add('early-eof', 'full', 'answer', events=early[:8])
    # A numeric suffix can be cut a second time. Use identical sequence
    # numbers and one quartet-aligned or deliberately shifted fragment.
    for offset, name in [(0, 'aligned'), (1, 'unaligned')]:
        fragment = full[9]['delta'][offset:offset+64]
        assert receipt['data'].index(fragment) % 4 == offset
        add(name, 'suffix', 'alignment' if offset else None,
            events=[dict(full[9], delta=fragment)])
    cancel = rows['cancel-replay']
    closed = deepcopy(cancel['events'])
    answer = cancel['resource']['output'][0]['content'][0]['text']
    for event in (full[17], dict(full[18], delta=answer), full[19]):
        closed.append(dict(event, sequence_number=len(closed)))
    add('cancel-closed', 'cancel-replay', events=closed)
    closed[-2]['delta'] = 'Unrelated speech'
    add('cancel-mismatch', 'cancel-replay', 'cancel', events=closed)
    for name, index, field in [('item', 8, 'item'), ('owner', 9, 'agent'), ('foreign-id', 10, 'item_id'),
                               ('content', 17, 'content_index'), ('output', 18, 'output_index'),
                               ('response', 8, 'response'), ('audio-done', 17, 'delta'),
                               ('text-done', 19, 'delta')]:
        events = deepcopy(full[:index+1])
        events[-1][field] = 'other' if field == 'item_id' else None
        add(name, 'full', 'frame', events=events)
    altered = deepcopy(full)
    altered[18]['delta'] = altered[18]['delta'][:2]
    add('cut-transcript', 'full', 'transcript', events=altered[:19])
    altered.insert(19, dict(altered[18], delta=full[18]['delta'][2:]))
    for i, event in enumerate(altered):
        event['sequence_number'] = i
    add('duplicate-transcript', 'full', 'duplicate', events=altered)
    for name, audio in [('null', None), ('format', dict(voice='Ryan', format='pcm')),
                        ('empty-id', dict(voice=dict(id=''), format='pcm16')),
                        ('unknown', dict(voice='Ryan', format='pcm16', speed=1))]:
        add(name, 'stored', 'option', body=dict(q4t_audio=audio))
    return samples
