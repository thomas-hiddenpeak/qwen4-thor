"""Compare retained public discovery entries to append receipts, without dispatch."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-original-result-recovery-20261219'
ACTIONS = HERE.parent / 'serve-appended-actions-20261220'
NATIVE = HERE.parent / 'serve-conversation-public-shapes-20261218/native.json.gz'


def fixtures():
    native = json.loads(gzip.decompress(NATIVE.read_bytes()))
    previous = runpy.run_path(str(ACTIONS / 'cases.py'))['fixtures']()
    cases, records = [], []

    def add(name, local, request, reply, *, ok=False, visible=True, posts=1):
        cases.append(dict(name=name, local=local, body=dict(items=request), target=source['target'],
                          key=source['key'], reply=reply, valid=ok, visible=visible, posts=posts))

    for group, label in [('native', 'conversation_item_9_valid'), ('native', 'conversation_item_10_valid'),
                         ('corrected', 'conversation_item_19_valid'), ('corrected', 'function')]:
        raw = {r['label']: r for r in native[group]}
        initial, source, replay = [raw[label + '/' + part] for part in ('item', 'original', 'replay')]
        assert all(r['status'] == 200 for r in (initial, source, replay))
        assert initial['reply'] == source['reply'] == replay['reply']
        assert source['key'] == replay['key'] and source['target'] == replay['target']
        assert replay['body'] == dict(source['body'], q4t_replay_only=True)
        row, = initial['reply']['data']
        records.append(row)
        kind, ident, page = row['type'], row['id'], replay['reply']
        assert source['body'] == dict(items=[dict(type='item_reference', id=ident)])
        if kind == 'tool_search_call':
            changes = [dict(arguments=value) for value in (None, [], {'arbitrary': [17, None, {'nested': 1}]})]
        elif kind == 'tool_search_output':
            changes = [dict(tools=[dict(type='function', name='sum', parameters=None, strict=None)])]
        else:
            assert kind == 'additional_tools'
            changes = [dict(role='user')]
            if label == 'function':
                fn, = row['tools']
                assert 'strict' not in initial['body']['items'][0]['tools'][0] and fn['strict'] is None
                changes += [dict(tools=[dict(fn, **v)]) for v in (
                    dict(strict=False), dict(name='other'), dict(parameters=None),
                    dict(parameters={'type': 'object', 'properties': {'x': {'type': 'string'}}}))]
            else:
                changes.append(dict(tools=[dict(type='mcp', server_label='example')]))
        if kind != 'additional_tools':
            changes += [dict(execution='client', call_id='changed'), dict(status='completed'),
                        dict(created_by='other'), dict(call_id='substitute')]
        for style, request in [('reference', source['body']['items']), ('implicit', [dict(id=ident)]),
                               ('full', initial['body']['items'])]:
            key = label + '/' + style
            add(key + '/ok', [row], request, page, ok=True)
            for n, change in enumerate(changes):
                add(key + '/' + str(n), [row], request, dict(page, data=[dict(row, **change)]),
                    visible=style != 'full')
        missing = dict(row)
        del missing['role' if kind == 'additional_tools' else 'call_id']
        for n, bad in enumerate((missing, dict(row, extra='unknown'))):
            add(label + '/bad/' + str(n), [bad], [dict(id=ident)], page, posts=0)

    call, result, empty, declaration = records
    schema = {'properties': {'headers': {'type': 'integer'}, 'authorization': {'const': True}}}
    child = dict(type='function', name='lookup', parameters=schema)
    ns = dict(type='namespace', name='project', description='docs', tools=[child])
    search = dict(call, id='search', execution='client', call_id='query', arguments=[7, None], status='completed')
    found = dict(result, id='found', execution='client', call_id='query', tools=[ns], status='completed')
    for entry in (declaration, found):
        item = dict(id=entry['id'])
        for field, value in [('headers', {'example': 'fixture'}), ('authorization', 'fixture')]:
            bad = dict(entry, tools=[dict(type='mcp', server_label='project', **{field: value})])
            add(entry['id'] + '/private/' + field, [bad], [item], dict(page, data=[entry]), posts=0)
    prior = next(r['local'] for r in previous['rows'] if r['name'] == 'mixed/ok')
    mixed = [*prior, *records, search, found]
    assert len(mixed) == 20 and len({r['type'] for r in mixed}) == 15
    request = [dict(id=r['id']) for r in mixed]
    page = dict(object='list', data=mixed, has_more=False, first_id=mixed[0]['id'], last_id=found['id'])
    add('mixed/ok', mixed[::-1], request, page, ok=True)
    add('partial/ok', [found], request, page, ok=True)
    changed = deepcopy(page)
    changed['data'][-2]['call_id'] = 'other'
    add('partial/unknown', [found], request, changed, ok=True)
    add('mixed/target', mixed, request, changed)
    for k, delta in enumerate([dict(strict=None), dict(parameters={}), dict(name='other'),
                                dict(parameters={'properties': {'authorization': {'const': True}}})]):
        changed = deepcopy(page)
        changed['data'][-1]['tools'][0]['tools'][0].update(delta)
        add('mixed/child/' + str(k), [found], request, changed)
    return dict(writes=previous['writes'], rows=cases)
