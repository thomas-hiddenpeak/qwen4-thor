"""Offline provenance, stable tool prompts, signed controls and HTTPS continuity."""
import copy
import gzip
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent / 'serve-compaction-input-ids-20261223'
spec = importlib.util.spec_from_file_location('previous', BASE / 'verify.py')
prior = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)
sha = prior.sha
ENTRY = 'src/server/responses_execution_compaction.cpp'
TEST = 'tests/server_responses_compaction_test.cpp'
NAME = b'compaction_tool_ids_are_stable_only_in_the_private_transcript'
TYPES = ('function', 'custom_tool', 'multi_agent')


def build(files, primary):
    old = json.loads(files['units-before/link.json'])
    new = json.loads(files['units-after/link.json'])
    before = prior.read(BASE / 'change-validation.json')['inputs'][ENTRY]
    after = sha((ROOT / ENTRY).read_bytes())
    assert before != after and old['binary'] != new['binary']
    assert int(files['units-before/rc']) == 1
    assert files['units-before/names.txt'].strip() == NAME
    failure = files['units-before/run.log']
    assert b'[FAIL] ' + NAME in failure and b'OutputJson(b.Compaction().request)' in failure
    names = files['units-after/names.txt'].splitlines()
    assert NAME in names and len(names) == len(set(names)) == 55
    assert int(files['units-after/rc']) == 0
    assert files['units-after/run.log'].splitlines() == [
        b'[PASS] ' + n for n in names] + [b'55 tests, 55 passed, 0 failed, 0 skipped']
    for link, probe, digest in ((old, 'selected-link.json', before),
                                (new, 'selected-after-link.json', after)):
        meta = json.loads(files[probe])
        assert meta['entry'] == sha(files['selected.cpp'])
        assert meta['files'][ENTRY] == digest
        assert meta['libs'] == link['libs'] == new['libs']
        assert meta['archive'] == link['archive'] == new['archive']
        for suffix, h in ((TEST, sha((ROOT / TEST).read_bytes())), (ENTRY, digest)):
            assert any(k.endswith('/' + suffix) and v == h for k, v in link['sources'].items())
    candidate = json.loads(files['stable-01/native.json'])
    assert candidate['original'] == primary['binary'] != candidate['engine']
    assert candidate['original_protocol'] == primary['protocol'] != candidate['protocol']
    assert ('ready ' + candidate['engine']).encode() in files['stable-01.log']
    src = files['stable-01/identity/generated/q4t/server/chat_protocol_sources.json']
    assert sha(src) == candidate['source_manifest']
    sources = json.loads(src)
    assert len(sources) == 1159 and sources[ENTRY] == candidate['changed'][ENTRY] == after
    assert sha(''.join(f'{k}:{v}\n' for k, v in sorted(sources.items())).encode()) == candidate['protocol']
    parent = json.loads(prior.unpack(BASE / 'inputs.tar.gz')['stable-01/native.json'])
    assert candidate['retained'] == parent['retained']
    assert candidate['changed'] == {**parent['changed'], ENTRY: after}
    for k, h in candidate['changed'].items():
        assert sha((ROOT / k).read_bytes()) == sources[k] == h
    raw = files['stable-01/rebuilt.json']
    assert sha(raw) == candidate['objects']
    assert candidate['archive'] == new['archive']
    assert len(json.loads(raw)) == candidate['recompiled'] == 121
    for obj in json.loads(raw).values():
        assert '-Werror' in obj['args'] and '-O3' in obj['args']
        if obj['source'] in sources:
            assert obj['source_sha256'] == sources[obj['source']]
    return candidate


def compare(files):
    for mode, budget in (('compact', 256), ('automatic', 192)):
        for kind in TYPES:
            tag = mode + '-' + kind
            for stage in ('baseline', 'follow'):
                data = json.loads(files[stage + '/summary.json'])[tag]
                changed = stage == 'baseline' and kind != 'multi_agent'
                expected = ([2, 3] if mode == 'compact' else [3, 4]) if changed else []
                assert data['different'] == expected and data['identical'] == (not changed)
                summaries, ids = [], []
                for attempt in ('a', 'b'):
                    prefix = stage + '/' + tag + '-' + attempt + '/'
                    raw = files[prefix + 'request.json']
                    assert raw == files['baseline/' + tag + '-a/request.json']
                    inputs = json.loads(raw)['input']
                    assert 'id' not in inputs[-1] and 'id' not in inputs[-2]
                    history = json.loads(files[prefix + 'history.json'])
                    body = json.loads(files[prefix + 'summary.json'])
                    transcript = prior.transcript(body, budget)
                    assert len(transcript) == len(history) == len(inputs)
                    assert transcript[-3]['id'] == 'msg_history'
                    assert transcript[-2]['type'] == kind + '_call'
                    assert transcript[-1]['type'] == kind + '_call_output'
                    assert transcript[-1]['call_id'] == transcript[-2]['call_id'] == 'ac'
                    for item, resolved, projected in zip(inputs, history, transcript, strict=True):
                        copy_of_item = resolved.copy()
                        if 'id' not in item and (not changed or resolved['type'] == 'message'):
                            copy_of_item.pop('id')
                        assert projected == copy_of_item
                    ids.append({item['id'] for item in history})
                    summaries.append(body)
                assert ids[0] & ids[1] == {'msg_history'}
                if changed:
                    prior.only_ids(*summaries, expected, budget)
                else:
                    assert summaries[0] == summaries[1]
                    stem = stage + '/' + tag
                    assert files[stem + '-a/summary.json'] == files[stem + '-b/summary.json']


def exercise(files, original, run):
    assert not run['issues']
    rows = {r['label']: r for r in run['log']}
    assert len(rows) == 18

    def check(tag, path, body, status=200):
        row = rows[tag]
        assert (row['status'], row['url'], row['payload']) == (status, path, body)
        assert row['selected'] == (tag != 'missing-header')
        return json.loads(row['wire'])

    for case, status in [('refused', 502), ('completed', 200)]:
        body = json.loads(files['historical-1476/' + case + '/request.json'])
        obj = check('explicit-' + case, '/v1/responses', body, status)
        if status == 502:
            assert obj['error']['code'] == 'compaction_refused'
        else:
            prior.answer(obj)
    count, stored = original['source-count']['path'], original['stored-reply']
    for i, kind in enumerate(TYPES[:2]):
        direct = json.loads(files[f'follow/compact-{kind}-a/request.json'])
        model = direct['model']
        before = check(f'source-{i}', count, dict(model=model, input=direct['input']))
        reply = check(f'direct-{i}', original['compact']['path'], direct)
        window = reply['output']
        assert [m['type'] for m in window] == ['message', 'compaction']
        assert window[0]['role'] == 'user' and window[1]['encrypted_content']
        after = check(f'count-{i}', count, dict(model=model, input=window))
        assert (before['input_tokens'], after['input_tokens']) == ((686, 700)[i], 147)
        req = stored['request'].copy()
        req.pop('previous_response_id')
        req['input'] = [*window, dict(role='user', content=req['input'])]
        prior.answer(check(f'answer-{i}', stored['path'], req))
        auto = json.loads(files[f'follow/automatic-{kind}-a/request.json'])
        obj = check(f'automatic-{i}', original['automatic']['path'], auto)
        prior.answer(obj)
        assert obj['output'][0]['type'] == 'compaction'
        for tag, body in [('direct', reply), ('automatic', obj)]:
            usage = run['counts'][f'{tag}-{i}']
            assert usage == body['usage'] and min(usage['input_tokens'], usage['output_tokens']) > 0
        sid = obj['id']
        page = check(f'input-{i}', f'/v1/responses/{sid}/input_items?order=asc', None)
        data = page['data']
        assert not page['has_more'] and len(data) == 5
        ids = [m['id'] for m in data]
        assert ids == run['ids'][i] and all(ids) and len(set(ids)) == 5
        assert ids[2] == 'msg_history'
        assert data[3]['type'] == kind + '_call' and data[3]['name'] == 'read_record'
        assert data[4]['type'] == kind + '_call_output'
        assert data[3]['call_id'] == data[4]['call_id'] == 'ac'
        req = dict(stored['request'], previous_response_id=sid)
        last = check(f'stored-{i}', stored['path'], req)
        prior.answer(last)
        assert last['previous_response_id'] == sid
        if not i:
            bad = copy.deepcopy(window)
            bad[0]['content'][0]['text'] = 'Different user history.'
            for err in (check('changed-user', count, dict(model=model, input=bad), 400),
                        check('missing-header', stored['path'], req, 400)):
                assert err['error']['code'] == 'invalid_encrypted_content'
    assert set(run['ids'][0]) & set(run['ids'][1]) == {'msg_history'}


def main():
    files = {'packages.json': (prior.PRIOR / 'packages.json').read_bytes()}
    for path, keys in [
            (prior.PRIOR / 'signed.tar.gz', ('programs.json',)),
            (prior.PRIOR / 'tools.tar.gz', ('tools-02/0-primary/wire.json.gz',)),
            (BASE / 'inputs.tar.gz', ('historical-1476/original.json',
                                       'historical-1476/completed/request.json',
                                       'historical-1476/refused/request.json')),
            (BASE / 'trials.tar.gz', ('history-01/result.json', 'history-01/0-primary/capabilities.wire')),
            (HERE / 'comparisons.tar.gz', None), (HERE / 'transport.tar.gz', None)]:
        group = prior.unpack(path)
        for k in keys or group.keys():
            assert k not in files
            files[k] = group[k]
    assert (HERE / 'lease.json').read_bytes() == files['tool-01/lease/exit.json']
    pair = json.loads(files['packages.json'])
    candidate = build(files, pair['primary'])
    compare(files)
    run = prior.trial(files, pair, candidate, 'tool-01', 19, 10)
    first = json.loads(gzip.decompress(files['tools-02/0-primary/wire.json.gz']))
    original = {r['name']: r for r in first['records']['compact']['requests']}
    exercise(files, original, run)
    print('PASS #1479 · 55 focused cases · six prompt pairs · 19 HTTPS · 686/700 to 147 · 794')


if __name__ == '__main__':
    main()
