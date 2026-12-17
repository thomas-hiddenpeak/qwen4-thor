"""Check the frozen native resolution, durable writes, request schemas and bundle."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import json
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from corpus import examples, identity, read, PIN, ORIGIN


def verify(data):
    pins = json.loads((here.parent/'serve-dense-object-reply-20261217/native.json').read_bytes())
    link = data['link']
    assert link['inputs'] == 1156 and link['manifest'] == pins['source_manifest']
    assert link['libs']['libq4t_server.a'] == pins['server']
    assert link['source'] == sha256((here/'resolve.cpp').read_bytes()).hexdigest()
    assert data['disk'] == read(PIN)['link']['disk_sha256']
    assert len(data['incomplete_drivers']) == 2
    assert all(code == 0 for code in data['suites']['exits'].values())
    assert 'ModuleNotFoundError' in data['logs']['contract.log']
    assert 'Ran 4 tests' in data['logs']['public-contract.log']
    assert data['logs']['public-contract.log'].strip().endswith('OK')
    tests = dict(candidate_inputs=10, chat_audio=9, documents=12, file_inputs=4,
                 generation_schema=34, history_association=22, stored_history=14)
    for name, n in tests.items():
        log = data['logs'][f'suite-test_{name}.py.log']
        assert f'Ran {n} tests' in log and log.strip().endswith('OK')
    assert sum(tests.values()) + 4 == 109
    assert json.loads(data['logs']['app-check.log'])['definitions'] == 4892

    items = dict(examples())
    assert len(items) == len({identity(row) for row in items.values()}) == 49
    disk, shared = data['native'], data['resolve']
    assert Counter(r['status'] for r in disk.values()) == {200: 36, 400: 56, 413: 6}
    assert Counter(r['status'] for r in shared.values()) == {200: 44, 400: 54}
    for name, batch in items.items():
        key = identity(batch)
        left, right = disk['create/'+name], disk['append/'+name]
        raw = shared['plain/'+name]
        assert raw == shared['agent/'+name]
        assert key == left['items'] == right['items'] == raw['items']
        assert left['status'] == right['status']
        if name in ('storage', 'deep-ok', 'long-key'):
            assert left['status'] == 413 and left['code'] == 'application_payload_capacity'
            assert raw['status'] == 200
        elif name == 'over-limit':
            assert left['status'] == 400 and raw['status'] == 200
        else:
            assert left['status'] == raw['status']
        if raw['status'] == 200:
            expected = []
            for call in batch:
                if call.get('type') == 'mcp_call':
                    err = call.get('error')
                    expected.append(identity(json.loads(err) if isinstance(err, str) else err))
            assert expected == raw['errors']
            if right['status'] == 200:
                assert expected == right['errors']

    routes = ('conversation_create', 'conversation_items_create', 'responses', 'input_tokens',
              'response_compact', 'agent_history_response_create', 'agent_history_input_tokens_request',
              'agent_history_response_compact')
    old, fixed = data['before'], data['after']
    assert len(old) == len(fixed) == 392 and set(old) == set(fixed)
    previous = Counter()
    for route in routes:
        for name, batch in items.items():
            key = route + '/' + name
            if route.startswith('conversation'):
                ref = disk[('create/' if route == 'conversation_create' else 'append/') + name]
            else:
                ref = shared[('agent/' if route.startswith('agent') else 'plain/') + name]
            assert old[key]['items'] == fixed[key]['items'] == ref['items']
            assert fixed[key]['accepted'] is (ref['status'] == 200)
            if old[key]['accepted'] != fixed[key]['accepted']:
                previous['accepted' if old[key]['accepted'] else 'rejected'] += 1
    assert previous == {'accepted': 126, 'rejected': 28}
    checks = data['bundle']
    assert len(checks['rows']) == 294
    for route in (*routes[:5], 'external_compact'):
        for name in items:
            actual = checks['rows'][route+'/'+name]
            assert actual == fixed[route.replace('external_compact', 'response_compact')+'/'+name]['accepted']
    assert checks['prior'] == {k: r['write']['status'] == 200
                               for k, r in read(ORIGIN)['native']['records'].items() if k != 'seal'}


if __name__ == '__main__':
    verify(read(here/'observations.json.gz'))
    print('PASS 98 native input resolutions, 98 storage decisions, 392 comparisons, 294 public checks, 48 regressions, 109 tests')
