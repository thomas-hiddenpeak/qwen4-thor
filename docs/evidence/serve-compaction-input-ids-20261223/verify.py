"""Offline checks of the synthetic compaction controls and Thor TLS receipts."""
import copy
import gzip
import hashlib
import json
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))

from tools.evalscope.nvml_process_query import fresh_sample, verify_lease_samples

PRIOR = HERE.parent / 'serve-paired-prompt-recovery-20261223'
ISSUED = HERE.parent / 'serve-combined-delivery-20261217/issued.json'
CONTROL = 'historical-1476/'
STABLE = 'stable-http-02'
OLD = 'history-01'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def unpack(name):
    with tarfile.open(HERE / name, 'r:gz') as tf:
        files = {p.name: tf.extractfile(p).read() for p in tf if p.isfile()}
        assert len(files) == len(tf.getmembers())
        return files


def monitor(files, name, passed):
    receipt = json.loads(files[name + '/lease/exit.json'])
    samples = [json.loads(row) for row in files[name + '/lease/nvml-queries.jsonl'].splitlines()]
    assert receipt['compute_backend'] == 'nvml' and receipt['lease_inherited_by_child']
    if passed:
        verify_lease_samples(receipt, samples)
    else:
        # Preserve COMMAND_FAILED. Verify only monitor integrity here.
        assert receipt['status'] == 'COMMAND_FAILED' and receipt['child_returncode'] == 1
        worker = receipt['nvml_session']
        assert worker['status'] == 'OK' and worker['worker_reaped']
        assert worker['queries'] == worker['completed_queries'] == len(samples) > 0
        assert worker['worker_returncode'] == 0
        seen = set()
        for i, row in enumerate(samples + [worker['shutdown']]):
            assert row['worker_pid'] == worker['worker_pid'] and row['status'] == 'OK'
            assert row['worker_lifetime'] == 'lease' and row['request_id'] not in seen
            seen.add(row['request_id'])
            if i < len(samples):
                assert row['operation'] == 'query'
                fresh_sample(row, row['api_calls'], i == 0)
            else:
                assert row['operation'] == 'shutdown' and row['api_calls'] == ['shutdown']
    assert not samples[0]['pids'] and not samples[-1]['pids']
    return {pid for sample in samples for pid in sample['pids']}, len(samples)


def check_build(files, primary):
    obj = json.loads(files['stable-01/native.json'])
    assert obj['original'] == primary['binary'] != obj['engine']
    assert obj['original_protocol'] == primary['protocol'] != obj['protocol']
    assert ('ready ' + obj['engine']).encode() in files['stable-01.log']
    raw = files['stable-01/identity/generated/q4t/server/chat_protocol_sources.json']
    assert sha(raw) == obj['source_manifest']
    sources = json.loads(raw)
    assert len(sources) == 1159
    data = ''.join(f'{k}:{v}\n' for k, v in sorted(sources.items()))
    assert sha(data.encode()) == obj['protocol']
    assert set(obj['changed']) == {
        'include/q4t/server/responses_compaction.h', 'src/server/responses_compaction.cpp',
        'src/server/responses_execution_compaction.cpp'}
    for key, digest in obj['changed'].items():
        assert sha((ROOT / key).read_bytes()) == sources[key] == digest
    raw = files['stable-01/rebuilt.json']
    assert sha(raw) == obj['objects']
    rebuilt = json.loads(raw)
    assert len(rebuilt) == obj['recompiled'] == 121
    assert set(obj['retained']).isdisjoint(rebuilt)
    for item in rebuilt.values():
        assert '-Werror' in item['args'] and '-O3' in item['args']
        if item['source'] in sources:
            assert sources[item['source']] == item['source_sha256']
    before = files['units-before/run.log']
    name = b'compaction_agent_summary_omits_only_fresh_storage_ids'
    assert b'[FAIL] ' + name in before and b'OutputJson(other.request)' in before
    link = json.loads(files['units-after/link.json'])
    test = 'tests/server_responses_compaction_test.cpp'
    assert all(any(p.endswith('/' + key) and value == sha((ROOT / key).read_bytes())
                   for p, value in link['sources'].items())
               for key in [test, *(k for k in obj['changed'] if k.endswith('.cpp'))])
    exact = 'units-after/exact/'
    names = files[exact + 'names.txt'].splitlines()
    assert name in names and len(set(names)) == len(names) == 54
    assert int(files[exact + 'rc']) == 0
    log = files[exact + 'output.log']
    assert log == files['units-after/run.log']
    assert log.splitlines() == [b'[PASS] ' + n for n in names] + [
        b'54 tests, 54 passed, 0 failed, 0 skipped']
    return obj


def transcript(body, budget):
    assert body['temperature'] == 0 and body['enable_thinking'] is False
    assert body['max_completion_tokens'] == budget
    return json.loads(body['messages'][-1]['content'].partition('\n\n')[2])


def only_ids(a, b, indexes, budget):
    x, y = (transcript(v, budget) for v in (a, b))
    assert [i for i, pair in enumerate(zip(x, y, strict=True))
            if pair[0] != pair[1]] == indexes
    other = copy.deepcopy(b)
    user = other['messages'][-1]
    for i in indexes:
        old, new = y[i]['id'], x[i]['id']
        assert dict(y[i], id=new) == x[i] and old != new
        assert user['content'].count(old) == 1
        user['content'] = user['content'].replace(old, new)
    assert a == other


def inputs(files, original):
    latest = json.loads(gzip.decompress(files['compact-02/0-primary/wire.json.gz']))
    assert original['source-count']['body']['input_tokens'] == 720
    report = json.loads(files['cpu-03/findings.json'])
    for mode, indexes, budget in (('compact', [0, 2, 3], 256), ('automatic', [0, 1, 3, 4], 192)):
        raw = original[mode]['request']
        assert next(r['request'] for r in latest['wire'] if r['name'] == mode) == raw
        assert [i for i, v in enumerate(raw['input']) if 'id' not in v] == indexes
        bodies = []
        for tag, field in zip(('a', 'b', 'pinned', 'control'),
                              ('first', 'second', 'pinned', 'control'), strict=True):
            prefix = f'cpu-03/{mode}-{tag}/'
            req = json.loads(files[prefix + 'request.json'])
            history = json.loads(files[prefix + 'history.json'])
            summary = files[prefix + 'summary.json']
            assert sha(summary) == report[mode][field]
            body = json.loads(summary)
            assert transcript(body, budget) == history
            if tag in ('a', 'b'):
                assert req == raw
                assert sha(files[prefix + 'request.json']) == report[mode]['raw_sha256']
            else:
                assert req == dict(raw, input=history) and body == bodies[0]
            bodies.append(body)
        only_ids(*bodies[:2], indexes, budget)
    info = json.loads(files[CONTROL + 'original.json'])
    assert info['ids'] == [0, 1, 3, 4]
    notes = info['notes']
    assert notes['completed']['id'] == original['automatic']['body']['id']
    row = 'id=' + notes['refused']['id'] + ' event=end '
    assert any(row in line and 'reason=compaction_refused ' in line
               for line in files['compact-02/0-primary/model.log'].decode().splitlines())
    for tag, note in notes.items():
        for name in ('request', 'summary'):
            data = files[CONTROL + tag + '/' + name + '.json']
            assert sha(data) == note[name]
            note[name + '_body'] = json.loads(data)
        history = transcript(note['summary_body'], 192)
        assert note['request_body'] == dict(original['automatic']['request'], input=history)
    only_ids(notes['completed']['summary_body'], notes['refused']['summary_body'],
             info['ids'], 192)
    return notes


def trial(files, pair, build, name, calls, generations):
    ok = name != 'stable-http-01'
    plan = json.loads(files[name + '/plan.json'])
    assert plan['registered'] == 794 and plan['issued_sha256'] == sha(ISSUED.read_bytes())
    assert plan['packages'] == pair and len(plan['protected']) == 20
    assert plan['maximum_starts'] == 1
    assert (plan['maximum_public_requests'], plan['maximum_model_requests']) == (calls, generations)
    for key, digest in plan['drivers'].items():
        assert sha(files[key]) == digest
    pids, _ = monitor(files, name, ok)
    prefix = name + '/0-primary/'
    run = json.loads(files[prefix + 'execution.json'])
    assert pids == {run['pid']} and run['model_exit'] == 0 and run['ports_free']
    assert run['role'] == 'primary' and run['profile'] == 'light'
    assert run['registered_unchanged'] and run['starts'] == 1
    quota = run['quota']
    assert quota['enabled'] and not quota['poisoned'] and quota['event'] == 'server_destroyed'
    for field in ('charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes',
                  'entries', 'contract_failures', 'backend_failures'):
        assert quota[field] == 0
    caps = json.loads(files[prefix + 'capabilities.wire'])
    reference = json.loads(files[OLD + '/0-primary/capabilities.wire'])
    if not ok:
        assert run['status'] == 'INCOMPLETE' and b'AssertionError' in files[name + '/run.log']
        assert caps['responses']['shell']['executor'] == 'client'
        assert reference['responses']['shell']['executor'] == 'by_environment'
        return
    result = json.loads(files[name + '/result.json'])
    assert result['runs'] == [run] and run['status'] == 'PASS'
    assert result['status'] == ('REPRODUCED' if name == OLD else 'PASS')
    assert plan['protected'] == result['protected']
    pkg = pair['primary']
    assert run['manifest' if name == OLD else 'parent_manifest'] == pkg['manifest_sha256']
    assert run['ingress'] == pkg['ingress_sha256']
    assert run['engine'] == (pkg['binary'] if name == OLD else build['engine'])
    assert run['protocol'] == (pkg['protocol'] if name == OLD else build['protocol'])
    assert caps == dict(reference, protocol_source_sha256=run['protocol'])
    assert run['capabilities'] == sha(files[prefix + 'capabilities.wire'])
    assert run['configuration'] == sha(files[prefix + 'settings.wire'])
    raw = files[prefix + 'wire.json.gz']
    assert sha(raw) == run['wire_sha256']
    data = json.loads(gzip.decompress(raw))
    assert calls == run['http_calls'] == len(data['log']) + 1
    assert generations == run['model_requests'] == sum(
        ' released=1 ' in row for row in data['ends'])
    return data


def answer(obj):
    assert obj['status'] == 'completed'
    text = ''.join(t['text'] for m in obj['output'] if m['type'] == 'message'
                   for t in m['content'] if t['type'] == 'output_text')
    assert text.strip() == '794'


def business(old, now, controls, original):
    for r, tag in zip(old['log'], ('refused', 'completed', 'completed', 'refused'), strict=True):
        assert r['case'] == tag and r['sha256'] == controls[tag]['request']
        if tag == 'refused':
            assert r['status'] == 502 and r['response']['error']['code'] == 'compaction_refused'
        else:
            assert r['status'] == 200 and any(m['type'] == 'compaction' for m in r['response']['output'])
            answer(r['response'])
    assert not now['issues']
    rows = {r['label']: r for r in now['log']}
    assert len(rows) == 16

    def get(label, url, payload, status=200):
        r = rows[label]
        assert r['url'] == url and r['payload'] == payload
        assert r['selected'] == (label != 'missing-header') and r['status'] == status
        return json.loads(r['wire'])

    err = get('explicit-refused', '/v1/responses', controls['refused']['request_body'], 502)
    assert err['error']['code'] == 'compaction_refused'
    answer(get('explicit-completed', '/v1/responses', controls['completed']['request_body']))
    count, follow = original['source-count']['path'], original['stored-reply']
    for i in (0, 1):
        bodies = {}
        for prefix, key, n, m in (('direct', 'compact', 852, 14), ('automatic', 'automatic', 1155, 18)):
            tag = f'{prefix}-{i}'
            req = original[key]
            obj = bodies[key] = get(tag, req['path'], req['request'])
            usage = obj['usage']
            assert usage == now['counts'][tag]
            assert (usage['input_tokens'], usage['output_tokens']) == (n, m)
        window = bodies['compact']['output']
        assert [r['type'] for r in window] == ['message', 'compaction']
        assert window[0]['role'] == 'user' and window[1]['encrypted_content']
        check = dict(model=original['compact']['request']['model'], input=window)
        assert 0 < get(f'count-{i}', count, check)['input_tokens'] < 720
        req = follow['request'].copy()
        req.pop('previous_response_id')
        req['input'] = [*window, dict(role='user', content=req['input'])]
        answer(get(f'answer-{i}', follow['path'], req))
        obj = bodies['automatic']
        answer(obj)
        assert obj['output'][0]['type'] == 'compaction'
        sid = obj['id']
        page = get(f'input-{i}', f'/v1/responses/{sid}/input_items?order=asc', None)
        data = page['data']
        assert not page['has_more'] and len(data) == 5
        assert data[2]['id'] == 'msg_history' and data[3]['call_id'] == data[4]['call_id'] == 'ac'
        ids = [r['id'] for r in data]
        assert ids == now['ids'][i] and all(ids) and len(set(ids)) == 5
        req = dict(follow['request'], previous_response_id=sid)
        stored = get(f'stored-{i}', follow['path'], req)
        answer(stored)
        assert stored['previous_response_id'] == sid
        if not i:
            bad = copy.deepcopy(check)
            bad['input'][0]['content'][0]['text'] = 'Different user history.'
            for refusal in (get('changed-user', count, bad, 400),
                            get('missing-header', follow['path'], req, 400)):
                assert refusal['error']['code'] == 'invalid_encrypted_content'
    assert set(now['ids'][0]) & set(now['ids'][1]) == {'msg_history'}


def main():
    pair = read(PRIOR / 'packages.json')
    files = {'packages.json': (PRIOR / 'packages.json').read_bytes()}
    for path in (PRIOR / 'signed.tar.gz', PRIOR / 'tools.tar.gz',
                 HERE / 'inputs.tar.gz', HERE / 'trials.tar.gz'):
        group = unpack(path)
        assert files.keys().isdisjoint(group)
        files.update(group)
    assert files[STABLE + '/lease/exit.json'] == (HERE / 'lease.json').read_bytes()
    first = json.loads(gzip.decompress(files['tools-02/0-primary/wire.json.gz']))
    original = {r['name']: r for r in first['records']['compact']['requests']}
    controls = inputs(files, original)
    build = check_build(files, pair['primary'])
    old = trial(files, pair, build, OLD, 5, 4)
    trial(files, pair, build, 'stable-http-01', 17, 10)
    now = trial(files, pair, build, STABLE, 17, 10)
    business(old, now, controls, original)
    print('PASS #1476 · 54 focused cases · old 502/200/200/502 · 17 HTTPS · original refusal preserved')


if __name__ == '__main__':
    main()
