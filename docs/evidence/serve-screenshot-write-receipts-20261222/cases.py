"""Native action histories, explicit requests and controlled receipt changes."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
NATIVE = runpy.run_path(str(HERE/'native.py'))
PREV = HERE.parent/'serve-reference-message-lookup-20261220'


def fixtures():
    history = runpy.run_path(str(PREV/'cases.py'))['fixtures']()
    native = json.loads(gzip.decompress((HERE/'native.json.gz').read_bytes()))
    NATIVE['verify'](native)
    rows = []

    def original(name):
        return native[name]['result']['value']['data']

    def add(label, name, *, tools=None, messages=None, data=None, items=None, valid=True, before=None, posts=1):
        entry = native[name]
        reply = deepcopy(entry['result']['value'])
        if data is not None:
            reply.update(data=data, first_id=data[0]['id'], last_id=data[-1]['id'])
        if before is None:
            before = tools is None
        rows.append(dict(name=label, target=entry['target'], key=entry['key'], local=messages, tools=tools,
                         body=entry['body'] if items is None else dict(items=items), reply=reply,
                         valid=valid, posts=posts, prior=before, old_posts=0 if tools else 1))

    for name, _ in NATIVE['vectors']():
        stored = original(name)
        for view in ('', '-selected', '-default'):
            entry = name + view
            add('unbound/' + entry, entry)
            ids = {x.get('id') for x in native[entry]['body']['items']}
            tools = [x for x in stored if x['id'] in ids and x['type'] != 'message']
            messages = [x for x in stored if x['id'] in ids and x['type'] == 'message']
            assert tools
            add('retained/' + entry, entry, tools=tools, messages=messages or None)
    add('plain', 'plain')
    add('masked-original', 'pair-default', tools=original('pair-default'))
    add('partial-original', 'pair-selected', tools=original('pair')[-1:])

    call, shot = original('pair')
    action, hidden = original('pair-default')
    file_call, file = original('batch')
    inline, = original('inline')
    add('restored-public-only', 'pair-selected', data=[call, dict(shot, status='failed', created_by='old')])
    for label, extra in [('failed', dict(status='failed')), ('creator', dict(created_by='old'))]:
        changed = dict(shot, **extra)
        add(label, 'pair', data=[call, changed], items=[call, changed], valid=False)
    no_id = dict(call)
    del no_id['id']
    add('no-id', 'pair', items=[no_id, shot], valid=False)
    bad_sources = dict(missing={}, dual=dict(image_url='AQ==', file_id='file'),
                       bad_file=dict(file_id='file/x'), empty=dict(image_url=''),
                       url=dict(image_url='https://u@x/'), null=dict(file_id=None, image_url='AQ=='),
                       pad=dict(image_url='AB=='), mime=dict(image_url='data:x'))
    for label, source in bad_sources.items():
        output = dict(type='computer_screenshot', **source)
        changed = dict(shot, output=output)
        add('direct/' + label, 'pair', items=[call, changed], data=[call, changed], valid=False)
        projected = {k:v for k,v in output.items() if k != 'image_url'}
        add('masked/' + label, 'plain', items=[changed], data=[dict(shot, output=projected)], valid=False)
        add('reference/' + label, 'pair-selected', data=[call, changed], valid=False, before=label != 'null')
        add('original/' + label, 'pair-selected', tools=[changed], valid=False, posts=0)
    add('unselected-leak', 'pair-default', data=[call, shot], valid=False, before=False)
    add('selected-hidden', 'pair-selected', tools=[hidden], valid=False, posts=0)
    add('duplicate', 'pair-default', tools=[shot, shot], valid=False, posts=0)
    add('foreign', 'pair-default', tools=[file], valid=False, posts=0)
    add('local-explicit-url', 'inline', items=[dict(inline, output=dict(inline['output'], image_url='AQ=='))],
        tools=[inline], valid=False, posts=0)
    add('local-explicit-hidden', 'plain', items=[dict(shot, output=dict(shot['output'], image_url='AQ=='))],
        data=[hidden], tools=[shot], valid=False, posts=0)
    for label, pair in [
            ('target', [action, dict(hidden, call_id='different')]),
            ('ack', [action, dict(hidden, acknowledged_safety_checks=[])]),
            ('pending', [dict(action, pending_safety_checks=[]), hidden]),
            ('action', [dict(action, action=dict(type='wait')), hidden]),
            ('status', [action, dict(hidden, status='incomplete')]),
            ('changed-kind', [action, dict(hidden, output=file['output'])]),
            ('reorder', [hidden, action])]:
        add('conflict/' + label, 'pair-default', tools=[call, shot], data=pair, valid=False)
    add('changed-address', 'pair-selected', data=[call, dict(shot, output=inline['output'])],
        tools=[shot], valid=False)
    add('changed-file', 'batch-default', tools=[file],
        data=[file_call, dict(file, output=dict(file['output'], file_id='other'))], valid=False)
    add('changed-actions', 'batch-selected', tools=[file_call],
        data=[dict(file_call, actions=file_call['actions'][::-1]), file], valid=False)
    add('invalid-action', 'pair', items=[dict(call, action=dict(type='bad')), shot],
        data=[dict(call, action=dict(type='bad')), shot], valid=False)
    message, another, result = original('mixed')
    add('changed-message', 'mixed-selected', messages=[message], tools=[another, result],
        data=[dict(message, content=[]), another, result], valid=False)
    assert len(rows) == len({r['name'] for r in rows})
    for previous in history['rows']:
        rows.append(dict(previous, name='prior/' + previous['name'], prior=previous['valid'],
                         old_posts=previous['posts']))
    return dict(writes=history['writes'], rows=rows)
