"""Compare direct and program tool lifecycle against native business records."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy
import tarfile

HERE = Path(__file__).resolve().parent
PREV = runpy.run_path(str(HERE.parent/'serve-tool-event-name-20261220/cases.py'))
PROGRAM = HERE.parent/'serve-programmatic-qualification-20261115/qualification.tar.gz'
encode = PREV['encode']


def decode(wire):
    return [json.loads(x[6:]) for x in wire.splitlines() if x.startswith('data: {')]


def cases():
    records = {}

    def add(label, body, events, expected='pass', *, after=None, cut=None, original=None, early=False):
        frames = deepcopy(events)
        for i, frame in enumerate(frames):
            frame['sequence_number'] = i
        saved = frames[-1]['response']
        state = saved['status']
        if state == 'completed':
            state = [[c['type'], c['name'], c['call_id'], c.get('arguments', c.get('input'))]
                     for c in saved['output'] if c['type'] in ('function_call','custom_tool_call')]
            assert state
        mode = 'lookup' if cut else 'stream'
        visible = frames[(after+1 if after is not None else 0):cut]
        wire = original or ''.join('event: '+e['type']+'\r\ndata: '+encode(e)+'\r\n\r\n' for e in visible)
        if original:
            assert decode(original) == visible
        progress = next(e['sequence_number'] for e in frames if e['type'] == 'response.output_item.added') - 1
        for beta in ([False] if cut else [False, True]):
            name = label + ('/beta' if beta else '/regular')
            assert name not in records
            records[name] = dict(body=body, mode=mode, beta=beta, rid=saved['id'], wire=wire,
                                 saved=encode(saved), after=after, last=len(frames)-1, early=early,
                                 held=progress if after is None else after,
                                 old='rejected' if expected == 'keep' else state,
                                 new=state if expected == 'pass' else 'rejected')

    native = json.loads(gzip.decompress(PREV['WIRE'].read_bytes()))
    for role, rows in native.items():
        for family in ('function', 'custom'):
            key = role+'/'+family+'/'
            request = deepcopy(rows[0]['request'])
            wire = rows[0]['body']
            base = decode(wire)
            field = 'arguments' if family == 'function' else 'input'
            if family == 'custom':
                PREV['custom'](request, base, json.loads(rows[2]['body']))
            add(key+'original', request, base, original=wire if family == 'function' else None)
            add(key+'suffix', request, base, after=3)
            add(key+'prefix', request, base, cut=5)
            frames = deepcopy(base)
            frames[3]['item'].pop('status', None)
            add(key+'omitted', request, frames)
            for status in ['completed', 'incomplete', 'in_progress', None]:
                frames = deepcopy(base)
                frames[3]['item']['status'] = status
                expected = 'keep' if status is None else 'pass' if status == 'in_progress' else 'fix'
                add(key+'start-'+str(status), request, frames, expected)
            frames = deepcopy(base)
            frames[3]['item'][field] = frames.pop(4)['delta']
            add(key+'prefilled', request, frames, 'fix')
            add(key+'prefilled-readback', request, frames, 'fix', cut=4, early=True)
            frames = deepcopy(base)
            frames[4]['delta'] = 'X'
            add(key+'mismatch', request, frames, 'keep')
            for status in ('incomplete', 'in_progress'):
                # Contradictory status on a closed item and its matching terminal.
                # Explicit incomplete must not follow arguments.done.
                frames = deepcopy(base)
                frames[7]['item']['status'] = status
                end = frames[-1]
                end['type'] = 'response.incomplete'
                end['response'].update(output=[frames[7]['item']], status='incomplete',
                                       completed_at=None, incomplete_details={'reason':'max_output_tokens'})
                add(key+'closed-'+status, request, frames, 'fix')
                add(key+'late-'+status, request, frames, 'fix', after=5)
                missing = frames[:6] + frames[8:]
                add(key+'missing-'+status, request, missing, 'fix')
                add(key+'missing-suffix-'+status, request, missing, 'fix', after=3)
                if status == 'incomplete':
                    add(key+'truncated', request, frames[:6]+frames[7:])
                    add(key+'after-close', request, frames[:6]+frames[7:], after=6)
                    add(key+'truncated-get', request, missing, cut=6)
            frames = deepcopy(base)
            frames[7]['item']['status'] = 'in_progress'
            add(key+'unfinished', request, frames, 'keep')

    # Two visible slots must remain independent. Only the second starts early.
    src = native['primary'][0]
    frames = decode(src['body'])
    req = dict(src['request'], parallel_tool_calls=True, tool_choice='auto')
    for frame in frames:
        if 'response' in frame:
            frame['response'].update(parallel_tool_calls=True, tool_choice='auto')
    second = deepcopy(frames[3:8])
    for event in second:
        event['output_index'] = 1
        if 'item' in event:
            event['item'].update(id='fc_second', call_id='call_second')
        else:
            event['item_id'] = 'fc_second'
    frames[-1]['response']['output'].append(deepcopy(second[-1]['item']))
    both = frames[:4]+second[:1]+frames[4:8]+second[1:]+frames[-1:]
    add('parallel/both', req, both)
    second[0]['item']['status'] = 'completed'
    add('parallel/second', req, both, 'fix')

    with tarfile.open(PROGRAM) as archive:
        prefix = 'managed-version-02/execution/namespace-call'
        request = json.load(archive.extractfile(prefix+'-request.json'))
        wire = archive.extractfile(prefix+'.wire').read().decode()
    program = decode(wire)
    assert len(program) == 8
    call = program[4]['item']
    assert call == program[6]['item'] and call['caller']['type'] == 'program'
    assert call['status'] == 'completed' and call['arguments'] == program[5]['arguments']
    add('program/original', request, program, original=wire)
    add('program/suffix', request, program, after=4)
    add('program/lookup', request, program, cut=5)
    for status in ['in_progress', 'incomplete', 'omitted']:
        frames = deepcopy(program)
        if status == 'omitted':
            frames[4]['item'].pop('status')
        else:
            frames[4]['item']['status'] = status
        add('program/start-'+status, request, frames, 'pass' if status == 'omitted' else 'fix')
    frames = deepcopy(program)
    text = call['arguments']
    frames[4]['item']['arguments'] = text[:-1]
    add('program/readback-prefix', request, frames, 'fix', cut=5)
    frames.insert(5, dict(type='response.function_call_arguments.delta', item_id=call['id'],
                          output_index=1, delta=text[-1:]))
    add('program/increment', request, frames, 'fix')
    add('program/late-increment', request, frames, 'fix', after=4)
    add('program/increment-readback', request, frames, 'fix', cut=6, early=True)
    frames[5]['delta'] = '!'
    add('program/wrong-bytes', request, frames, 'keep')
    return records
