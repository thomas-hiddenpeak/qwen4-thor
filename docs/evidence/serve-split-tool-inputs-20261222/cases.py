"""Derive append receipts from archived media and approval records. No writes."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / 'serve-fixed-parent-inputs-20261222'
BUILD = runpy.run_path(str(BASE / 'cases.py'))


def page(rows, more=False):
    return dict(object='list', first_id=rows[0]['id'], last_id=rows[-1]['id'],
                data=deepcopy(rows), has_more=more)


def split(original, groups, limit=2):
    row = deepcopy(original)
    source, before = row['source'], row['before']
    all_items = [r for p in row['pages'] for r in p['data']]
    prefix, current = all_items[:len(before['items'])], all_items[len(before['items']):]
    assert prefix == before['items']
    inputs = row['body']['input']
    assert len(current) == len(inputs)
    earlier = set()
    row['appends'] = []
    for indices in groups:
        submitted = [inputs[i] for i in indices]
        targets = [v['call_id'] for v in submitted]
        actual = [current[i] for i in indices]
        assert targets == [r['call_id'] for r in actual]
        receipt = page(actual)
        for result in receipt['data']:
            if result['type'] == 'custom_tool_call_output':
                assert result.pop('status') == 'completed'
        row['appends'].append(dict(conversation=before['conversation'], submitted=dict(items=submitted),
                                   receipt=receipt, targets=dict(call_ids=targets),
                                   results={k: source['results'].pop(k) for k in targets}))
        before['items'].extend(deepcopy(actual))
        earlier.update(indices)
    remaining = [i for i in range(len(inputs)) if i not in earlier]
    row['body']['input'] = [inputs[i] for i in remaining]
    row['proof']['call_ids'] = [r['call_id'] for r in row['body']['input'] if 'call_id' in r]
    history = before['items'] + [current[i] for i in remaining]
    pages = [page(history[i:i+limit], i+limit < len(history)) for i in range(0, len(history), limit)]
    row.update(pages=pages, limit=limit, budget=len(pages), calls=len(pages)+1)
    return row


def media(original, *, custom=False, triple=False):
    row = deepcopy(original['custom' if custom else 'single-page'])
    source, before = row['source'], row['before']['items']
    history = row['pages'][0]['data']
    # One late result. Mark both its declaration and its actual invocation.
    index = 1 if custom else 0
    for catalog in (source['request']['input'][0], before[0], history[0]):
        catalog['tools'][index]['async'] = True
    for call in (source['resource']['output'][index], before[index+2], history[index+2]):
        call['async'] = True
    if triple:
        other = dict(before[3], id='extra', call_id='other', **{'async': True})
        for catalog in (source['request']['input'][0], before[0], history[0]):
            catalog['tools'][1]['async'] = True
        for call in (source['resource']['output'][1], before[3], history[3]):
            call['async'] = True
        source['resource']['output'].append(other)
        before.append(deepcopy(other))
        history.insert(4, deepcopy(other))
        source['results']['other'] = 'another'
        received = dict(type='function_call_output', call_id='other', output='another')
        row['body']['input'].append(received)
        history.append(dict(received, id='other_out', status='completed'))
        row['pages'][0] = page(history)
    return row


def cases():
    video = runpy.run_path(str(BUILD['VIDEO'] / 'cases.py'))['cases']()
    mixed = runpy.run_path(str(BUILD['MCP'] / 'cases.py'))['cases']()
    regular = media(video)
    third = media(video, triple=True)
    two = split(third, [[0], [2]])
    reverse = split(third, [[2, 0]])
    custom = split(media(video, custom=True), [[1]])
    single = split(regular, [[0]])
    rows = {}

    def add(name, base=single, outcome='answer', calls=None):
        row = deepcopy(base)
        row.update(outcome=outcome, calls=row['calls'] if calls is None else calls)
        rows[name] = row
        return row

    add('video/file')
    add('video/snapshot')
    add('video/custom', custom)
    add('video/reverse', reverse)
    add('video/two-appends', two)
    add('video/one-page', split(regular, [[0]], 100))
    add('video/boundary', split(regular, [[0]], 5))
    for kind in ('omitted', 'null', 'selected'):
        row = add('video/' + kind)
        posted = row['body']['input'][0]
        del posted['call_id']
        if kind == 'null':
            posted['call_id'] = None
        elif kind == 'selected':
            first = row['appends'][0]
            submitted = first['submitted']['items'][0]
            del submitted['call_id']
            for item in (submitted, first['receipt']['data'][0], row['before']['items'][-1],
                         row['pages'][-1]['data'][0]):
                item['name'] = 'video'
    for name in ('no-proof', 'id-only', 'empty', 'wrong-owner', 'wrong-target', 'changed-result',
                 'wrong-submission', 'wrong-receipt', 'missing-id', 'extra', 'incomplete', 'first', 'last',
                 'repeat', 'duplicate-id', 'ambiguous', 'page-only', 'inserted', 'wrong-status', 'fixed'):
        c = add('video/' + name, outcome='rejected', calls=0)
        batch = c['appends'][0]
        before, ack = c['before']['items'], batch['receipt']
        if name == 'no-proof':
            del c['appends']
        if name == 'id-only':
            c['appends'] = [batch['targets']]
        if name == 'empty':
            c['appends'] = []
        if name == 'wrong-owner':
            batch['conversation'] = 'foreign'
        if name == 'wrong-target':
            batch['targets']['call_ids'] = ['cversion']
        if name == 'changed-result':
            batch['results']['cvideo'] = 'other'
        if name == 'wrong-submission':
            batch['submitted']['items'][0]['output'] = 'other'
        if name == 'wrong-receipt':
            ack['data'][0]['output'] = 'other'
        if name == 'missing-id':
            del ack['data'][0]['id']
        if name == 'extra':
            ack['data'].append(deepcopy(ack['data'][0]))
        if name == 'incomplete':
            ack['has_more'] = True
        if name in ('first', 'last'):
            ack[name + '_id'] = 'other'
        if name == 'repeat':
            c['source']['results'].update(batch['results'])
        if name == 'duplicate-id':
            before[-1]['id'] = before[2]['id']
        if name == 'ambiguous':
            del batch['submitted']['items'][0]['call_id']
        if name == 'page-only':
            before[-1]['output'] = c['pages'][-1]['data'][0]['output'] = 'other'
        if name == 'inserted':
            c.update(limit=100, budget=1)
            before.insert(-1, dict(before[1], id='extra_message'))
        if name == 'wrong-status':
            del before[-1]['status']
        if name == 'fixed':
            parent = c['source']['resource']['id']
            for obj in (c['body'], c['before'], c['reply']):
                del obj['conversation']
                obj['previous_response_id'] = parent
    add('video/wrong-order', two, 'rejected', 0)['appends'].reverse()
    bad = add('video/same-twice', two, 'rejected', 0)
    bad['appends'][1] = deepcopy(bad['appends'][0])
    bad = add('video/wrong-row-order', reverse, 'rejected', 0)
    batch = bad['appends'][0]
    batch['receipt'] = page(batch['receipt']['data'][::-1])
    bad = add('video/custom-view', custom, 'rejected', 0)
    bad['appends'][0]['receipt']['data'][0]['status'] = 'completed'
    add('video/custom-no-status', custom, 'rejected', 4)['pages'][-1]['data'][0].pop('status')
    changed = add('video/other-id', outcome='rejected')['pages'][-1]
    changed['first_id'] = changed['data'][0]['id'] = 'changed'
    add('video/change-after', outcome='rejected')['pages'][-1]['data'][0]['output'] = 'other'
    add('video/late-wrong', outcome='rejected')['pages'][-1]['data'][1]['output'] = '{"rev":795}'
    for i in range(3):
        add('video/drop-' + str(i), single, 'disconnect', i + 2)['pages'][i] = 'disconnect'
    for label in ('allow', 'deny'):
        source = mixed[label + '/recorded']
        pos, = [i for i, r in enumerate(source['body']['input']) if r['type'] == 'function_call_output']
        item = split(source, [[pos]], 3)
        add(label + '/decision', item)
        add(label + '/snapshot', item)
        add(label + '/no-ledger', item, 'rejected', 0)['appends'][0].pop('results')
        add(label + '/no-review', item, 'rejected', 0)['source'].pop('review')
        add(label + '/drop', item, 'disconnect')['pages'][-1] = 'disconnect'
        add(label + '/changed', item, 'rejected', 3)['pages'][1]['data'][2]['output'] += ' '
    return rows
