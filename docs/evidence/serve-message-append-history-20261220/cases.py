"""Use both recorded native write histories and the retained cross-version receipt."""
from collections import Counter
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PHASES = HERE.parent/'serve-history-phases-20261219'
METADATA = HERE.parent/'serve-history-text-metadata-20261217'
MEDIA = HERE.parent/'serve-explicit-media-receipts-20261220'
TARGET = '/v1/conversations/conv_history/items'


def recorded(path):
    receipt = json.loads((path.parent/'change-validation.json').read_bytes())
    raw = path.read_bytes()
    assert sha256(raw).hexdigest() == receipt['artifacts'][str(path.relative_to(HERE.parents[2]))]
    return raw


def page(items):
    return dict(object='list', has_more=False, first_id=items[0]['id'], last_id=items[-1]['id'], data=items)


def matching(items):
    # No successful native page exists for these cases. A matching but
    # impossible result is exactly what the reader should reject.
    result = []
    for i, row in enumerate(deepcopy(items)):
        row.setdefault('id', 'item_'+str(i))
        row.setdefault('type', 'message')
        row.setdefault('status', 'completed')
        if isinstance(row['content'], str):
            row['content'] = [dict(type='input_text', text=row['content'])]
        for part in row['content']:
            if part['type'] == 'output_text':
                part['logprobs'] = []
        result.append(row)
    return page(result)


def fixtures():
    recorded(MEDIA/'cases.py')
    current = runpy.run_path(str(MEDIA/'cases.py'))['fixtures']()
    rows = current['rows']
    assert len(rows) == 162
    for row in rows:
        row.update(name='prior/'+row['name'], previous=row['expected'])
    recorded(PHASES/'cases.py')
    inputs = dict(runpy.run_path(str(PHASES/'cases.py'))['samples']())
    original = json.loads(gzip.decompress(recorded(PHASES/'observations.json.gz')))['native']
    before, after = (original[k]['rows'] for k in ('before', 'after'))
    assert len(inputs) == 89 and before.keys() == after.keys() == inputs.keys()
    counts = Counter()

    def add(name, items, reply, accepted, old=True, key='verify-history'):
        rows.append(dict(name=name, body=dict(items=items), target=TARGET, key=key, reply=reply,
                         expected=accepted, previous=old))

    for name, items in inputs.items():
        previous, updated = before[name], after[name]
        old, new = [v['observed']['append'][0] for v in (previous, updated)]
        counts[old, new] += 1
        ok = 200 in (old, new)
        native = updated['page'] if new == 200 else previous['page']
        assert len(native) == (len(items) if ok else 0)
        reply = page(native) if ok else matching(items)
        # Duplicate IDs already failed the earlier identity check.
        add('history/'+name, items, reply, ok, old=name != 'repeated')
    assert counts == {(200,200):34, (400,200):7, (200,400):19, (400,400):29}

    trace = json.loads(recorded(PHASES/'lookup.json'))['native']
    found = trace['append']['found']
    assert found['status'] == 200 and trace['appended'] == found['value']
    assert trace['append']['fresh']['status'] == 400
    short = dict(role='user', phase='commentary', content='retained')
    add('legacy/exact', [short], found['value'], True, key='append')
    item, = found['value']['data']
    for mode, raw in [('id', dict(id=item['id'])), ('null', dict(type=None, id=item['id'])),
                      ('typed', dict(type='item_reference', id=item['id']))]:
        add('legacy/'+mode, [raw], found['value'], True)
        add('legacy/'+mode+'-bad', [raw], page([dict(item, phase='invalid')]), False, old=False)
    changed = [dict(item, phase='final_answer')]
    add('legacy/substituted', [short], page(changed), False, old=False)
    for label, msg in [('wrong-role',dict(short, role='stranger')),
                       ('phase',dict(short, phase=0)), ('wrong-status',dict(short, status='unknown')),
                       ('partial',dict(role='assistant', content=[dict(type='input_text', text='x')], id='a'))]:
        items = [dict(role='user', content='unchanged'), msg]
        add('mixed/'+label, items, matching(items), False)
    for label, extra in [('false', dict(type=False)), ('blank', dict(type='')),
                         ('number', dict(type=0)), ('phase', dict(phase=0)),
                         ('content', dict(type=None, content='retained')),
                         ('role', dict(type='item_reference', role='user'))]:
        add('reference/'+label, [dict(id=item['id'], **extra)], found['value'], False)

    current['writes']['application_state']['stored_write_receipts']['post_paths'].append('/v1/conversations')
    recorded(METADATA/'cases.py')
    saved = json.loads(gzip.decompress((HERE/'upgrade.json.gz').read_bytes()))
    assert saved['files'] == 236 and saved['before'] == saved['after']
    assert len(saved['rows']) == 78
    early = json.loads((HERE.parent/'serve-combined-delivery-20261217/primary-linked.json').read_bytes())
    latest = json.loads((HERE.parent/'serve-container-expiry-20261220/after-link.json').read_bytes())
    assert saved['links']['early']['linked'] == early['libraries']
    assert saved['links']['early']['engine'] == early['engine']
    assert all(saved['links']['current'][k] == latest[k] for k in ('manifest', 'engine', 'linked'))
    for pin in saved['links'].values():
        assert pin['inputs']['probe.cpp'] == sha256(recorded(PHASES/'probe.cpp')).hexdigest()
    for case in runpy.run_path(str(METADATA/'cases.py'))['cases']():
        for mode in ('create', 'hidden', 'shown'):
            label = case['case']+'/'+mode
            result = saved['rows'][label]
            assert result['found'] == 200 and result['changed'] == result['missing'] == 409
            assert result.get('fresh') == (400 if case['field'] else None)
            reply = result['reply']
            if mode != 'create':
                expected = deepcopy(case['items'])
                for part in expected[0]['content']:
                    if mode == 'hidden' or 'logprobs' not in part:
                        part['logprobs'] = []
                assert reply == page(expected)
            rows.append(dict(name='metadata/'+label, body=dict(items=case['items']), target=result['target'],
                             key='original', reply=reply, expected=True, previous=True))
            if mode == 'shown' and case['case'] == 'sample_score':
                original = rows[-1]
                for field, value in [('text', 'changed'), ('logprobs', [])]:
                    different = deepcopy(reply)
                    different['data'][0]['content'][1][field] = value
                    rows.append(dict(original, name='changed/'+field, reply=different,
                                     previous=False, expected=False))
                for field, value in [('bytes', [True]), ('logprob', 'bad')]:
                    invalid = deepcopy(reply)
                    invalid['data'][0]['content'][1]['logprobs'][0][field] = value
                    rows.append(dict(original, name='wrong-type/'+field, reply=invalid,
                                     body=dict(items=invalid['data']), previous=True, expected=False))
    assert len(rows) == len({r['name'] for r in rows})
    return current
