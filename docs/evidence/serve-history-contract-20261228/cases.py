"""Replay local tool history independently of the SDK request and the returned page."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
INPUT = runpy.run_path(str(HERE.parent/'serve-result-media-20261228/cases.py'))
STREAM = runpy.run_path(str(HERE.parent/'serve-structured-dispatch-20261220/cases.py'))
VERSIONS = INPUT['VERSIONS']
MODES = ('get', 'stream', 'numeric', 'lookup', 'key-json', 'key-stream')
HISTORY = ('reference', 'previous_response_id', 'conversation', 'sealed')


def place(row, where, kind, output):
    """Only the application has the saved records. Leave SDK history references intact."""
    body = row['body']
    call = dict(type=kind, id='saved_call', call_id='prior', status='completed')
    if kind == 'computer_call':
        call.update(action=dict(type='screenshot'), pending_safety_checks=[])
    else:
        call['name'] = 'lookup'
        call['arguments' if kind == 'function_call' else 'input'] = '{}'
    result = dict(type=kind+'_output', id='out', call_id='prior', status='completed', output=output)
    items = [call, result]
    query = dict(role='user', content=body['input'])
    if where == 'terminal':
        body['input'] = [call]
        # Only the terminal response and its output event carry this receipt.
        original = json.dumps(json.loads(row['saved'])['output'][1])
        for field in ('wire','saved'):
            assert original in row[field]
            row[field] = row[field].replace(original, json.dumps(result))
    elif where == 'submitted':
        body['input'] = [*items, query]
    elif where == 'reference':
        body['input'] = [dict(id=call['id']), dict(type='item_reference', id=result['id']), query]
        row['history'] = dict(referenced_items=items)
    elif where == 'sealed':
        envelope = 'q4tc1:cmp_a:q4t1:fixture'
        body['input'] = [dict(type='compaction', id='cmp_a', encrypted_content=envelope), query]
        row['history'] = dict(sealed_prefix=dict(encrypted_content=envelope, items=items))
    else:
        assert where in ('conversation', 'previous_response_id')
        if where == 'conversation' and kind == 'custom_tool_call':
            # Public conversation items omit both custom status fields.
            for item in items:
                del item['status']
        key = 'conv_old' if where == 'conversation' else 'resp_old'
        body[where] = key
        row['history'] = dict(inherited={where:key, 'items':items})

        def echo(reply):
            reply[where] = dict(id=key) if where == 'conversation' else key
            return json.dumps(reply)

        row['saved'] = echo(json.loads(row['saved']))
        lines = row['wire'].splitlines(keepends=True)
        for i, line in enumerate(lines):
            if line.startswith('data: {'):
                frame = json.loads(line[6:])
                if 'response' in frame:
                    ending = line[len(line.rstrip()):]
                    frame['response'] = json.loads(echo(frame['response']))
                    lines[i] = 'data: '+json.dumps(frame)+ending
        row['wire'] = ''.join(lines)


def cases():
    stock = STREAM['cases']()
    rows = {}

    def add(where, kind, label, output, valid, *, all_routes=False, answer=False, legacy=True):
        seed = 'sibling/prior' if where == 'terminal' else ('function/async' if answer else 'function/tool-only')
        for mode in MODES if all_routes else ('get',):
            for beta in (False, True):
                suffix = mode+('-beta' if beta else '')
                row = deepcopy(stock[seed+'/'+suffix])
                place(row, where, kind, output)
                name = '/'.join((where, kind, label, suffix))
                assert name not in rows and row['beta'] == beta
                rows[name] = dict(row, valid=valid, legacy_valid=legacy, include=[], where=where,
                                  target='both' if answer else 'tool')

    for kind in ('function_call','custom_tool_call'):
        for name, part, function, strict in INPUT['parts']():
            valid = function if kind == 'function_call' else strict
            for where in HISTORY:
                add(where, kind, name, [part], valid, all_routes=name in ('image-detail','file-both'),
                    answer=name in ('image-detail','file-both'))
            # Previously checked direct submissions must still stop before a lookup.
            if name in ('image-mask','image','file-name-null','image-cache'):
                add('submitted', kind, name, [part], valid, legacy=valid)
            # Returned results use the published output union, including detail.
            if name in ('image-detail','file-both','image-mask','image-both'):
                add('terminal', kind, name, [part], strict, all_routes=True)
    shot = dict(type='computer_screenshot')
    for where in (*HISTORY,'submitted'):
        for name, source, ok in [
                ('hidden',shot,where != 'submitted'), ('file',dict(shot,file_id='file_a'),True),
                ('url',dict(shot,image_url='AQ=='),True), ('bad',dict(shot,image_url='AB=='),False),
                ('both',dict(shot,image_url='AQ==',file_id='file_a'),False)]:
            add(where, 'computer_call', name, source, ok, all_routes=name in ('hidden','both'))
    return rows
