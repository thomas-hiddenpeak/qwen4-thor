"""Replay decision checks against recorded native pages and outgoing SDK bodies."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-audio-source-routing-20261218'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0')
ROUTES = ('responses', 'input_tokens', 'response_compact', 'conversation_create', 'conversation_items_create')


def identity(path):
    return sha256(path.read_bytes()).hexdigest()


def checks(record):
    samples = dict(runpy.run_path(str(HERE / 'cases.py'))['samples']())
    assert len(samples) == 89
    reference = json.loads((PRIOR / 'after-link.json').read_bytes())
    pins = {'probe.cpp': identity(HERE / 'probe.cpp')}
    for stage in ('before', 'after'):
        native = record['native'][stage]
        local = record[stage]
        if stage == 'after':
            source = 'src/server/responses_item_shape.cpp'
            pins[source] = identity(ROOT / source)
        assert native['link']['inputs'] == pins
        for name in ('manifest', 'linked'):
            assert native['link'][name] == reference[name]
        assert set(local) == set(ROUTES)
        assert set(samples) == set(native['rows'])
        for route in ROUTES:
            assert set(local[route]) == set(samples)
        for key, batch in samples.items():
            parts = key.split('-')
            expected = key == 'pair'
            if len(parts) == 3:
                role, phase, form = parts
                assert role in ('user', 'developer', 'system', 'assistant')
                expected = (phase in ('omitted', 'None') or
                            (phase in ('commentary', 'final_answer') and role == 'assistant'))
            earlier = key in ('pair', 'mixed') or (len(parts) == 3 and parts[1] != 'invalid'
                      and (parts[2] != 'page' or (parts[1] == 'omitted' and parts[0] != 'assistant')))
            allowed = earlier if stage == 'before' else expected
            for route in ROUTES:
                assert local[route][key] is allowed, (stage, route, key)
            item = native['rows'][key]
            observed = item['observed']
            assert observed['prepare'] == observed['count']
            assert observed['create'] == observed['append']
            assert bool(item['page']) == allowed
            for name in ('create', 'prepare'):
                answer = observed[name]
                ok = allowed if name == 'create' else allowed and expected
                if ok:
                    assert answer == [200]
                else:
                    assert answer[:2] == [400, 'invalid_request'], (name, key, answer)
                    if earlier and not expected:
                        field = 'items' if name == 'create' else 'input'
                        assert answer[2] == f'{field}[{len(batch)-1}].phase'
            if allowed:
                assert len(batch) == len(item['page'])
                for old, page in zip(batch, item['page']):
                    assert page['role'] == old['role'] and page['id'] == old.get('id', page['id'])
                    assert page.get('phase', 'missing') == old.get('phase', 'missing')
                    parts = old['content']
                    if isinstance(parts, str):
                        parts = [{'text': parts}]
                    assert [p['text'] for p in parts] == [p['text'] for p in page['content']]
    for route in ROUTES:
        a, b = record['before'][route], record['after'][route]
        assert sum(a[k] and not b[k] for k in a) == 19
        assert sum(b[k] and not a[k] for k in a) == 7
    print('89 batches, five routes per document, 95 false accepts and 35 false rejects corrected')


def upgrade(data, clients):
    baseline = data['before']
    assert baseline['read'] == baseline['count'] == dict(
        status=400, code='invalid_request', value=dict(param='input[0].status'))
    legacy = data['old']
    assert legacy['legacy'] == baseline['legacy']
    assert legacy['legacy']['data'][0]['phase'] == 'commentary'
    for name in ('conversation', 'compact', 'reference'):
        path = 'items[0]' if name == 'reference' else 'input[0].phase'
        assert legacy[name] == dict(status=400, code='invalid_request', value=dict(param=path))
    assert legacy['missing'] == dict(status=409, code='stored_write_outcome_unknown', value=None)
    assert data['conflict'] == dict(status=409, code='item_identity_conflict', value=None)
    first, last = data['pages']
    assert first['has_more'] and not last['has_more']
    rows = first['data'] + last['data']
    assert len(rows) == len({r['id'] for r in rows}) == 4
    assert rows == baseline['valid']['data'] == data['appended']['data'] == data['reopened']['data']
    assert [r['phase'] for r in rows] == [None, 'commentary', 'final_answer', None]
    assert [r['content'][0]['text'] for r in rows] == ['Read the version', '791', '792', 'confirm']
    for source in ('full', 'conv', 'refs'):
        for reply in data['current'][source]:
            assert reply['status'] == 200 and reply['value'][:4] == rows
            extra = reply['value'][4:]
            if source == 'conv':
                assert len(extra) == 1 and extra[0]['id'] not in {r['id'] for r in rows}
                assert dict(extra[0], id=None) == dict(type='message', role='user', id=None,
                    status='completed', content=[dict(type='input_text', text='verify')])
            else:
                assert not extra
    assert data['compact'] == dict(status=200, code='', value=dict(
        source=rows, retained=[rows[0], rows[3]], count=2))
    assert set(clients) == set(TAGS)
    for tag in TAGS:
        read = dict(limit='2', order='asc')
        assert clients[tag] == dict(version=tag.split('-')[1],
                                    reads=[read, dict(read, after=first['last_id'])],
                                    writes=[dict(model='cpu', input=rows)])
    print('Thor reopen, original references, full page and conversation, compaction plan, six SDKs')


def receipt_lookup(result):
    for stage in ('first', 'final'):
        assert set(result[stage]) == {'conversation_create', 'conversation_items_create'}
        for observed in result[stage].values():
            expected = {f'{role}-{phase}-{op}': stage == 'final' and op == 'lookup'
                        for role in ('user', 'developer', 'system')
                        for phase in ('commentary', 'final_answer') for op in ('new', 'lookup')}
            expected['ending'] = [stage == 'first', False] * 2
            assert observed == expected
    native = result['native']
    for op, name in [('create', 'created'), ('append', 'appended')]:
        assert native[op] == dict(
            found=dict(status=200, code='', value=native[name]),
            missing=dict(status=409, code='stored_write_outcome_unknown', value=None),
            unkeyed=dict(status=400, code='invalid_request', value=dict(param='q4t_replay_only')),
            fresh=dict(status=400, code='invalid_request', value=dict(param='items[0].phase')),
            changed=dict(status=409, code='idempotency_key_conflict', value=None))
    assert native['page'] == native['appended']
    assert native['created']['object'] == 'conversation'
    for key in ('page', 'original'):
        page = native[key]
        item, = page['data']
        assert page['first_id'] == item['id'] == page['last_id'] and not page['has_more']
        assert item == dict(role='user', type='message', id=item['id'], status='completed',
                            phase='commentary', content=[dict(type='input_text', text='retained')])
    print('Two conversation routes, 12 old-body lookups restored, two matching original receipts')


if __name__ == '__main__':
    result = json.loads(gzip.decompress((HERE / 'observations.json.gz').read_bytes()))
    checks(result)
    upgrade(result['native']['upgrade'], result['sdk'])
    receipt_lookup(json.loads((HERE / 'lookup.json').read_bytes()))
