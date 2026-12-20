"""Build keyed append lookups from archived native replies, never executing actions."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-original-result-recovery-20261219'
NATIVE = HERE.parent / 'serve-conversation-public-shapes-20261218/native.json.gz'
LABELS = [f'conversation_item_{n}_valid' for n in (12, 13, 14, 15, 23, 24)] + ['shell', 'patch']


def fixtures():
    # Do not derive the local record from the reply being checked.
    raw = {row['label']: row for row in json.loads(gzip.decompress(NATIVE.read_bytes()))['native']}
    root = '/v1/conversations'
    writes = dict(application_state=dict(stored_write_receipts=dict(
        header='Idempotency-Key', match='same_client_key_target_and_body', lookup_field='q4t_replay_only',
        lookup_value=True, missing_receipt='stored_write_outcome_unknown',
        post_paths=[root + '/{conversation_id}/items'])))
    cases, actions = [], []

    def add(name, local, request, reply, *, ok, visible=True, posts=1):
        cases.append(dict(name=name, local=local, body=dict(items=request), target=source['target'],
                          key=source['key'], reply=reply, valid=ok, visible=visible, posts=posts))

    for label in LABELS:
        original, source, replay = [raw[label + '/' + part] for part in ('item', 'original', 'replay')]
        assert all(x['status'] == 200 for x in (original, source, replay))
        assert original['reply'] == source['reply'] == replay['reply']
        assert replay['target'] == source['target'] and replay['key'] == source['key']
        assert replay['body'] == dict(source['body'], q4t_replay_only=True)
        page = replay['reply']
        item, = original['reply']['data']
        actions.append(item)
        identifier = item['id']
        assert source['body'] == dict(items=[dict(type='item_reference', id=identifier)])
        kind = item['type']
        if kind == 'shell_call':
            changes = [dict(action=dict(item['action'], **change)) for change in (
                dict(commands=['different']), dict(timeout_ms=0), dict(max_output_length=1))]
            changes.extend((dict(environment=dict(type='local')), dict(caller=dict(type='program', caller_id='p'))))
        elif kind == 'shell_call_output':
            changes = [dict(max_output_length=0), dict(caller=dict(type='direct'))]
            if item['output']:
                row, = item['output']
                changes.extend(dict(output=[dict(row, **change)]) for change in (
                    dict(stdout='altered'), dict(stderr='altered'), dict(outcome=dict(type='timeout')),
                    dict(outcome=dict(type='exit', exit_code=1))))
        elif kind == 'local_shell_call':
            changes = [dict(action=dict(item['action'], **change)) for change in (
                dict(command=['changed']), dict(env={'dynamic_sdk_key': 'changed'}), dict(user=None),
                dict(working_directory='/other'), dict(timeout_ms=42))]
        elif kind == 'apply_patch_call':
            changes = [dict(operation=dict(item['operation'], **change)) for change in (
                dict(path='different'), dict(diff='other'), dict(type='update_file'))]
        elif kind == 'apply_patch_call_output':
            changes = [dict(output=None), dict(status='failed')]
        else:
            assert kind == 'local_shell_call_output'
            changes = [dict(output='changed'), dict(status=None)]
        full = dict(original['body']['items'][0], id=identifier)
        for key, request in [('reference', source['body']['items']), ('implicit', [dict(id=identifier)]),
                             ('full', [full])]:
            prefix = label + '/' + key
            add(prefix + '/ok', [item], request, page, ok=True)
            for n, change in enumerate([dict(call_id='other'), *changes]):
                # A local-shell result can restore a target distinct from its item ID.
                visible = key != 'full' or (kind == 'local_shell_call_output' and n == 0)
                add(prefix + '/' + str(n), [item], request, dict(page, data=[dict(item, **change)]),
                    ok=False, visible=visible)
        for name, bad in [('null', dict(item, call_id=None)), ('missing', dict(item, call_id='')),
                          ('shape', dict(item, extra='unknown'))]:
            add(label + '/local/' + name, [bad], [dict(id=identifier)], page, ok=False, posts=0)
    prior = json.loads(gzip.decompress((PRIOR / 'observations.json.gz').read_bytes()))
    known = prior['samples']['tools']['reply']['data']
    mixed = [*known, *actions[:6]]
    assert len(mixed) == 14 and len({row['type'] for row in mixed}) == 12
    page = dict(object='list', data=mixed, first_id=mixed[0]['id'], last_id=mixed[-1]['id'], has_more=False)
    request = [dict(id=row['id']) for row in mixed]
    add('mixed/ok', mixed[::-1], request, page, ok=True)
    for index in (1, 5, 7, 8, 10, 12):
        altered = deepcopy(page)
        row = altered['data'][index]
        if index == 1:
            row['approve'] = not row['approve']
        elif index in (5, 7):
            row['output'] = 'changed'
        else:
            row['call_id'] = 'unrelated'
        add('mixed/' + str(index), mixed, request, altered, ok=False)
    return dict(writes=writes, rows=cases)
