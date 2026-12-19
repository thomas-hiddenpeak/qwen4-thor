"""Re-evaluate native history, SDK and TLS observations without GPU or network."""
import base64
from copy import deepcopy
import gzip
from hashlib import sha256
from itertools import product
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-audio-source-routing-20261218'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0')
ROLES = ['system', 'developer', 'assistant', 'user']
PNG = {'blue': '78501ffe57b89b043ce29590b546a4d85b159a3bc381afbd2fba3bd3f764f828',
       'green': '81d294c6c31e7bae9c728628d13cf3da30a33045ebe659741c0ea479ef9df509'}


def zipped(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def digest(data):
    return sha256(data).hexdigest()


def check_image(row, color):
    url = row['content'][1]['image_url']
    assert url.startswith('data:image/png;base64,')
    assert digest(base64.b64decode(url.split(',', 1)[1], validate=True)) == PNG[color]


def pages(history, mode):
    first, second = history[mode]
    assert first['has_more'] and not second['has_more']
    assert len(first['data']) == len(second['data']) == 2
    return first['data'] + second['data']


def history_checks(h):
    full, masked = pages(h, 'visible'), pages(h, 'masked')
    assert [r['role'] for r in full] == ROLES and len({r['id'] for r in full}) == 4
    assert h['refs'] == [dict(id=r['id'], type='item_reference') for r in full]
    assert full[2]['phase'] == 'commentary'
    for i, row in enumerate(full):
        check_image(row, ['blue', 'green'][i % 2])
        assert row == dict(h['raw'][i], type='message', id=row['id'], status='completed')
        hidden = deepcopy(row)
        hidden['content'][1]['image_url'] = None
        assert hidden == masked[i]
    for key in ['original', 'reopened', 'referenced']:
        assert h[key] == [h['visible'], h['masked']]
    for name in ['visible', 'refs', 'raw', 'masked']:
        for i in range(4):
            for stage in ['before', 'after']:
                calls = h[stage]['result'][name][i]
                expected = 400 if name == 'masked' or (stage == 'before' and i < 3) else 200
                assert [r['status'] for r in calls] == [expected] * 2
                if expected == 200:
                    for r in calls:
                        one, = r['value']
                        assert one == dict(full[i], id=one['id'] if name == 'raw' else full[i]['id'])
        batch = h['batch'][name]
        assert len(batch) == 2
        for r in batch:
            if name == 'masked':
                assert r['status'] == 400
            else:
                assert r['status'] == 200 and len(r['value']) == 4
                for i, row in enumerate(r['value']):
                    assert row == dict(full[i], id=row['id'] if name == 'raw' else full[i]['id'])
    assert h['saved'] == h['lookup'] and h['lookup']['status'] == 200
    assert h['lookup']['value']['data'] == masked
    assert h['compaction']['status'] == 200
    assert h['compaction']['value'] == dict(source=full, retained=full, count=0)
    assert len(h['conversation']) == 2
    for reply in h['conversation']:
        assert reply['status'] == 200 and reply['value'][:-1] == full
        assert reply['value'][-1]['content'] == [dict(type='input_text', text='Next')]
    assert [r['status'] for r in h['foreign'] + [h['foreign_create'], h['foreign_page']]] == [404] * 4
    changed = {'changed', 'changed_text', 'changed_role'}
    assert set(h['controls']) == changed | {'duplicate', 'masked', 'mixed', 'extra'}
    for k, row in h['controls'].items():
        want = (409, 'item_identity_conflict') if k in changed else (400, 'invalid_request')
        assert [(r['status'], r['code']) for r in row['prepare'] + [row['append']]] == [want] * 3
        assert row['remaining'] == []
        assert (row['lookup']['status'], row['lookup']['code']) == (409, 'stored_write_outcome_unknown')


def clients(host):
    h = host['history']
    valid = {f'{name}-{i}' for name in ['visible', 'raw', 'refs'] for i in [0, 1, 2, 3, 'batch']}
    valid.add('file_id')
    for stage, rows in host['schemas'].items():
        assert set(rows) == {'responses', 'input_tokens', 'response_compact', 'conversation_create',
                             'conversation_items_create'}
        for values in rows.values():
            assert len(values) == 29
            wanted = valid if stage == 'after' else valid - {'visible-2', 'visible-batch', 'file_id'}
            assert {k for k, ok in values.items() if ok} == wanted
    assert len(host['sdk']) == 12 and set(host['schemas']) == {'before', 'after'}
    for tag, mode in product(TAGS, ['visible', 'masked']):
        row = host['sdk'][tag + '-' + mode]
        query = dict(order='asc', limit='2')
        if mode == 'visible':
            query['include[]'] = 'message.input_image.image_url'
        assert row['reads'] == [query, dict(query, after=h[mode][0]['last_id'])]
        assert row['items'] == pages(h, mode) and row['version'] == tag.split('-')[1]
        assert row['writes'] == [dict(model='cpu', input=row['items'] if mode == 'visible' else h['refs'])]
    assert host['audit']['inventory_current'] and not host['audit']['errors']
    assert host['audit']['mutation_checks'] == 41
    assert 'Ran 5 tests' in (HERE / 'schema.log').read_text() and (HERE / 'schema.log').read_text().endswith('OK\n')

def previous_test(k):
    prior = {'tests/server_responses_state_test.cpp':
             '2abbade66978158784a824f74a707d77cf4f0063f50684b70234457e71e4c7d8',
             'tests/server_responses_context_test.cpp':
             'a367ba91a325289611d2d4528e14d8ff4b79f9eda1d0bc2ea1eb20c1f9c9b56f'}
    if k in prior:
        return prior[k]
    return digest(((HERE if k == 'entry.cpp' else ROOT) / k).read_bytes())


def identity(device, history):
    prior = json.loads((PRIOR / 'native.json').read_text())
    sources = zipped(PRIOR / 'sources.json.gz')
    before = history['before']['link']
    assert before['manifest'] == prior['source_manifest'] and before['engine'] == prior['engine']
    assert before['linked']['libq4t_server.a'] == prior['server']
    assert before['inputs'] == {'probe.cpp': digest((HERE / 'probe.cpp').read_bytes()),
                                'src/server/responses_item_shape.cpp':
                                'f40f65b6cfb1f3c50e1234e6a38a3811031380f9a4b62f5d76d94cf2f3b25576'}
    assert history['after']['link'] == device['indexes']['probe']
    assert len(device['ingress']['objects']) == 22
    for stage, tests in [('verified', 82), ('indexes', 132)]:
        data = device[stage]
        final = stage == 'indexes'
        native = data['native']
        assert digest(data['sources'].encode()) == native['source_manifest']
        assert len(sources) == 1157 and len(native['objects']) == 328
        assert native['prior'] == prior['engine'] and native['prior_server'] == prior['server']
        current = json.loads(data['sources'])
        assert current.keys() == sources.keys()
        assert {k: [sources[k], v] for k, v in current.items() if v != sources[k]} == native['changed']
        if final:
            first = device['verified']['native']['changed']
            assert len(first) == 5 and all(native['changed'][k] == v for k, v in first.items())
            assert native['changed'].keys() - first.keys() == {
                'include/q4t/server/responses_input.h', 'src/server/responses_execution.cpp',
                'src/server/responses_plan.cpp', 'src/server/responses_input.cpp'}
            for k, sha in data['units']['inputs'].items():
                assert previous_test(k) == sha
        for link in (data['probe'], data['units']):
            assert link['engine'] == native['engine'] and link['manifest'] == native['source_manifest']
            assert link['linked']['libq4t_server.a'] == native['server']
        assert data['probe']['inputs'] == {'after.cpp': before['inputs']['probe.cpp']}
        assert f'{tests} tests, {tests} passed, 0 failed, 0 skipped' in data['tests']
        assert data['tests'].count('[PASS]') == tests
        assert data['limits']['probe'] == data['probe']['binary']
        expected = []
        for phase, inst, guide, n, op in product([None, 'commentary', 'final_answer'],
                                                 [False, True], [False, True], [8, 9],
                                                 ['prepare', 'count']):
            path = 'input[0].content[8]'
            if not final:
                path = 'input' if guide else ('input[0].content[9]' if phase else path)
            expected.append([phase, inst, guide, n, op, 200 if n == 8 else 400, None if n == 8 else path])
        assert data['limits']['rows'] == expected


def tls(device, stage, total, samples):
    data = device[stage]
    result = data['result']
    native = data['native']
    lease = json.loads((HERE / (stage + '-lease.json')).read_text())
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
    nvml = lease['nvml_session']
    assert nvml['status'] == 'OK' and nvml['worker_reaped'] and nvml['worker_returncode'] == 0
    assert nvml['completed_queries'] == nvml['queries'] == len(data['queries']) == samples
    assert all(r['status'] == 'OK' for r in data['queries'])
    assert {tuple(r['pids']) for r in data['queries']} == {(), (result['pid'],)}
    assert not data['queries'][-1]['pids']
    assert result['status'] == 'PASS' and result['starts'] == 1 and result['model_exit'] == 0
    assert result['protected_unchanged'] and len(result['protected']) == 13 and result['ports_free']
    assert result['registered_revision'] == 794 and result['private_records'] > 0
    assert result['engine'] == native['engine'] and result['protocol'] == native['protocol']
    assert result['ingress'] == device['ingress']['binary']
    assert any('shutdown complete (0 in-flight remaining)' in x for x in data['model'])
    quota, = [json.loads(x[x.index('{'):]) for x in data['model'] if 'server_destroyed' in x]
    assert quota['live_bytes'] == quota['charged_bytes'] == 1986560 and quota['entries'] == 2
    assert not any(quota[k] for k in ('poisoned', 'pending_bytes', 'unknown_bytes',
                                      'contract_failures', 'backend_failures'))
    business = result['business']
    assert business['status'] == 'PASS' and not business['errors']
    assert len(business['requests']) == len(data['messages']) == total
    status, sent, replies = {}, {}, {}
    for call in business['requests']:
        name = call['name']
        body, raw = data['messages'][name]
        assert name not in status and call['actual'] == call['expected']
        assert call['request'] == digest(body.encode()) and call['reply'] == digest(raw.encode())
        status[name] = call['actual']
        sent[name] = json.loads(body or 'null')
        replies[name] = json.loads(raw)
        assert call['owner'] == ('beta' if name in ('other-page', 'other-ref', 'chat-user') else 'alpha')
    for name, count in business['counts'].items():
        assert replies[name]['input_tokens'] == count > 0
    for name, item in business['answers'].items():
        row = replies[name]
        if name == 'chat-user':
            assert row['choices'][0]['finish_reason'] == 'stop'
            answer = row['choices'][0]['message']['content']
            prompt = row['usage']['prompt_tokens']
        else:
            assert row['status'] == 'completed'
            answer = ''.join(p['text'] for m in row['output'] if m['type'] == 'message'
                             for p in m['content'] if p['type'] == 'output_text')
            prompt = row['usage']['input_tokens']
        assert answer.strip() == item['answer'] and item['color'] == answer.strip().lower()
        assert item['prompt'] == prompt > 0
    return {k: v for k, v in status.items() if v != 200}, sent, replies, business['answers']


def business_checks(device):
    bad, sent, replies, answers = tls(device, 'verified', 31, 50)
    assert bad == {'other-page': 404, 'other-ref': 404, 'masked-replay': 400, 'changed': 409,
                   'chat-system': 400, 'chat-developer': 400, 'chat-assistant': 400}
    assert replies['changed']['error']['code'] == 'item_identity_conflict'
    full = replies['full']['data']
    assert [x['role'] for x in full] == ROLES and full[2]['phase'] == 'commentary'
    assert len(answers) == 11 and answers['chat-user']['color'] == 'green'
    for i, role in enumerate(ROLES):
        color, other = ('blue', 'green') if i % 2 == 0 else ('green', 'blue')
        check_image(full[i], color)
        hidden = deepcopy(full[i])
        hidden['content'][1]['image_url'] = None
        assert replies['append']['data'][i] == hidden
        assert sent['ref-' + role]['input'][0] == dict(type='item_reference', id=full[i]['id'])
        assert sent['count-full-' + role]['input'][0] == full[i]
        swapped = sent['swap-' + role]['input'][0]
        assert swapped['role'] == role
        check_image(swapped, other)
        assert answers['ref-' + role]['color'] == color and answers['swap-' + role]['color'] == other
        assert (replies['count-ref-' + role]['input_tokens'] == replies['count-full-' + role]['input_tokens']
                == answers['ref-' + role]['prompt'] == [261, 261, 276, 265][i])
    assert sent['page']['input'][0] == full[2]
    assert sent['conversation']['conversation'] == replies['attach']['id']
    assert answers['conversation'] == answers['page'] == answers['ref-assistant']
    bad, sent, replies, answers = tls(device, 'indexes', 8, 39)
    assert bad == {f'limit-{a}-{b}': 400 for a, b in product(['count', 'generate'], ['plain', 'guided'])}
    for name in bad:
        assert replies[name]['error']['param'] == 'input[0].content[8]'
        assert len(sent[name]['input'][0]['content']) == 9
        assert ('text' in sent[name] and 'instructions' in sent[name]) == name.endswith('guided')
    assert len(sent['eight']['input'][0]['content']) == 8 and replies['eight']['input_tokens'] == 734
    assert sent['after']['conversation'] == replies['record']['id']
    check_image(sent['record']['items'][0], 'green')
    assert answers['after']['color'] == 'green'
    assert answers['after']['prompt'] == replies['count-after']['input_tokens'] == 276



def review_checks(record, device):
    final = record['device']
    history_checks(record['history'])
    assert record['history']['after']['link'] == final['probe']
    assert record['audit']['inventory_current'] and not record['audit']['errors']
    old = json.loads(device['indexes']['sources'])
    new = json.loads(final['sources'])
    assert new.keys() == old.keys()
    assert {k for k in new if new[k] != old[k]} == {
        'include/q4t/server/responses_execution.h', 'src/server/responses_execution.cpp',
        'src/server/responses_execution_files.cpp', 'src/server/responses_state.cpp'}
    assert digest(final['sources'].encode()) == final['native']['source_manifest']
    for k, (_, sha) in final['native']['changed'].items():
        assert new[k] == sha
    assert final['native']['prior'] == device['indexes']['native']['prior']
    for link in [final['units'], final['probe']]:
        assert link['engine'] == final['native']['engine']
        assert link['manifest'] == final['native']['source_manifest']
        assert link['linked']['libq4t_server.a'] == final['native']['server']
    assert final['probe']['inputs'] == device['indexes']['probe']['inputs']
    for k, sha in final['units']['inputs'].items():
        assert previous_test(k) == sha
    assert '158 tests, 158 passed, 0 failed, 0 skipped' in final['tests']
    assert '[PASS] responses_state_media_identity_survives_removing_the_last_image' in final['tests']
    assert '[PASS] responses_state_media_errors_refer_to_submitted_fields' in final['tests']
    assert final['limits']['rows'] == device['indexes']['limits']['rows']
    assert final['limits']['probe'] == final['probe']['binary']
    paths = dict(own='input[0].content[8]', full='input[0].content[8]', inherited='conversation',
                 ref='input[0]', ref_history='input[0]', tool='input[2].output[0]',
                 tool_history='input[2].output[0]')
    for stage in ('before', 'after'):
        fixed = stage == 'after'
        h = record[stage]['history']
        assert len(h['rows']) == 20 and h['target'] == [] and h['original'] == h['source']
        for role, kind in product(ROLES, ['drop', 'edited', 'retype', 'full', 'new']):
            row = h['rows'][role + '-' + kind]
            source = h['source'][ROLES.index(role)]
            check_image(source, 'blue')
            if kind == 'new':
                assert row['item']['id'] != source['id']
            else:
                assert row['item']['id'] == source['id']
            if kind == 'drop':
                assert row['item']['content'] == source['content'][:1]
            if kind == 'full':
                assert row['item'] == source
            if kind in ['full', 'new']:
                want = [200, 200]
            elif fixed:
                want = [409, 409, 409]
            else:
                want = [400 if kind == 'retype' else 200, 200, 409]
            assert [r['status'] for r in row['replies']] == want
            assert all(r['code'] == 'item_identity_conflict' for r in row['replies'] if r['status'] == 409)
        positions = record[stage]['positions']
        assert len(positions) == 56
        assert {tuple(r[:4]) for r in positions} == set(product(paths, [8, 9], [False, True], ['prepare', 'count']))
        for label, size, _, _, status, code, param in positions:
            if size == 8:
                assert (status, code, param) == (200, '', '')
            else:
                assert (status, code) == (400, 'invalid_request')
                assert (param == paths[label]) == fixed
    bad, sent, replies, answers = tls(dict(device, review=final), 'review', 21, 40)
    assert len(bad) == 14
    for op in ('count', 'generate'):
        for action in ('drop', 'edited'):
            key = action + '-' + op
            assert bad[key] == 409 and replies[key]['error']['code'] == 'item_identity_conflict'
            assert sent[key]['input'][0]['id'] == replies['visible']['data'][0]['id']
            if op == 'generate':
                assert sent[key]['store'] is False
        for action, path in [('conversation', 'input[0].content[7]'),
                             ('previous_response_id', 'input[0].content[7]'),
                             ('inherited', 'conversation'), ('reference', 'input[0]'),
                             ('tool', 'input[2].output[0]')]:
            key = action + '-' + op
            assert bad[key] == 400 and replies[key]['error']['param'] == path
    assert sent['original']['input'][0] == replies['visible']['data'][0]
    assert sent['after']['input'][0] == dict(type='item_reference', id=sent['original']['input'][0]['id'])
    assert answers['after'] == answers['original'] and answers['after']['color'] == 'green'
    assert answers['after']['prompt'] == replies['count-original']['input_tokens'] == 276


def expansion_checks(expansion, record):
    review = record['device']
    old = json.loads(review['sources'])
    sources = json.loads(expansion['sources'])
    native = expansion['native']
    assert sources.keys() == old.keys()
    assert {k for k in sources if sources[k] != old[k]} == {
        'include/q4t/server/file_expansion.h', 'include/q4t/server/responses_execution.h',
        'include/q4t/server/responses_input.h', 'src/server/file_expansion.cpp',
        'src/server/responses_execution.cpp', 'src/server/responses_execution_compaction.cpp',
        'src/server/responses_execution_files.cpp', 'src/server/responses_input.cpp',
        'src/server/responses_plan.cpp'}
    assert digest(expansion['sources'].encode()) == native['source_manifest']
    prior = zipped(PRIOR / 'sources.json.gz')
    assert native['changed'] == {k: [prior[k], v] for k, v in sources.items() if prior[k] != v}
    for k, (_, sha) in native['changed'].items():
        assert digest((ROOT / k).read_bytes()) == sha
    assert expansion['audit']['inventory_current'] and not expansion['audit']['errors']
    assert '165 tests, 165 passed, 0 failed, 0 skipped' in expansion['tests']
    for k, sha in expansion['units']['inputs'].items():
        assert digest(((HERE if k == 'entry.cpp' else ROOT) / k).read_bytes()) == sha
    assert '[PASS] input_binding_paths_identity_conflicts_and_atomic_subsets' in expansion['tests']
    for link in [expansion['units'], expansion['history']['after']['link'], expansion['probes'][1]]:
        assert link['engine'] == native['engine'] and link['manifest'] == native['source_manifest']
        assert link['linked']['libq4t_server.a'] == native['server']
    assert expansion['history']['after']['link']['binary'] == expansion['limits']['probe']
    assert expansion['limits']['rows'] == review['limits']['rows']
    history_checks(expansion['history'])
    assert record['after']['positions'] == expansion['bounds']['positions']
    for k, row in expansion['bounds']['history']['rows'].items():
        def status(batch):
            return [[r['status'], r['code']] for r in batch['replies']]
        assert status(row) == status(record['after']['history']['rows'][k])
    expected = dict(own='input[0].content[0].image_url', ref='input[0]',
                    inherited='conversation', tool='input[1].output[0].image_url')
    for key, probe, build in zip(('before', 'after'), expansion['probes'], (review['native'], native)):
        assert probe['inputs'] == {'probe.cpp': digest((HERE / 'geometry.cpp').read_bytes())}
        assert probe['engine'] == build['engine'] and probe['manifest'] == build['source_manifest']
        assert probe['linked']['libq4t_server.a'] == build['server']
        assert probe['binary'] == expansion[key]['binary']
        rows = expansion[key]['results']
        assert len(rows) == 48
        assert {tuple(r[:4]) for r in rows} == set(product(['header', 'geometry', 'valid'], expected,
                                                         ['disabled', 'auto'], ['prepare', 'count']))
        for case, name, _, _, status, code, path in rows:
            if case == 'valid':
                assert (status, code, path) == (200, '', None)
            else:
                assert status == 400
                assert code == ('invalid_file_image' if case == 'header' else 'media_geometry_invalid')
                assert (path == expected[name]) == (key == 'after')


if __name__ == '__main__':
    # Retain both earlier candidates, including the original negative observations.
    assert digest((HERE / 'host.json.gz').read_bytes()) == 'f012ca6021e54c615a7a2e445fd4e562087e2b8306885cc50bf3667a3c2877c5'
    assert digest((HERE / 'device.json.gz').read_bytes()) == '2a18f8e40731f77e9a84db797d92b3ee4dfd866f9674f72a04b22b938fe80888'
    assert digest((HERE / 'review.json.gz').read_bytes()) == '019556c317583200978dcb17358c60ab37a9e7542dfb6b6fa856759c935fc5a3'
    host, device = [zipped(HERE / (name + '.json.gz')) for name in ('host', 'device')]
    history_checks(host['history'])
    clients(host)
    identity(device, host['history'])
    business_checks(device)
    review = zipped(HERE / 'review.json.gz')
    review_checks(review, device)
    expansion_checks(zipped(HERE / 'expansion.json.gz'), review)
    print('PASS history, six SDKs, five routes, 165 native tests, 48 + 56 + 48 part controls, 31 + 8 + 21 HTTPS calls')
