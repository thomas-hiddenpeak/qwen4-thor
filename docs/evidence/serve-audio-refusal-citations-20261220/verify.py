"""Read only the recorded Thor and SDK exchanges. No model, listener or SDK needed."""
import base64
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.examples import chat_client as chat


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def host_checks():
    parent = HERE.parent/'serve-batch-network-20261220'
    base = read(parent/'native.json')
    new = read(HERE/'native.json')
    src = 'src/server/chat_audio_history.cpp'
    test = 'tests/server_chat_audio_output_test.cpp'
    old = read(parent/'sources.json.gz')
    now = read(HERE/'sources.json.gz')
    assert len(now) == 1157 and now.keys() == old.keys()
    assert [k for k in old if old[k] != now[k]] == [src]
    assert new['changed'] == {src: [old[src], sha((ROOT/src).read_bytes())]}
    assert now[src] == new['changed'][src][1]
    assert sha(gzip.decompress((HERE/'sources.json.gz').read_bytes())) == new['source_manifest']
    for k in ('engine', 'protocol', 'server'):
        assert new['prior' if k == 'engine' else 'prior_'+k] == base[k] != new[k]
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert len(new['objects']) == 9 and 'CMakeFiles/q4t_server.dir/'+src+'.o' in new['objects']
    assert new['retained'] == {**base['retained'], main: new['objects'][main], 'libq4t_server.a': new['server']}
    h = read(HERE/'host.json.gz')
    assert 'Thor' in h['model'] and h['arch'] == 'aarch64'
    assert h['audit']['mutation_checks'] == 41 and not h['audit']['errors']
    assert 'Ran 10 tests' in h['contract'] and h['contract'].rstrip().endswith('OK')
    for name, code in h['drivers'].items():
        compile(code, name, 'exec')
    failures = {'chat_audio_history_short_transcript_keeps_refusal_range',
                'chat_audio_history_citation_stays_on_original_refusal'}
    selected = set(re.findall(r'Q4T_TEST\(\s*(\w+)\)', (ROOT/test).read_text()))
    assert len(selected) == 20
    assert failures <= set((ROOT/'tools/release/required_host_tests.txt').read_text().splitlines())
    for label, binary, failed in [('first', base, failures), ('units', new, set())]:
        link = read(HERE/(label+'-link.json'))
        assert (link['manifest'], link['engine']) == (binary['source_manifest'], binary['engine'])
        assert link['linked']['libq4t_server.a'] == binary['server']
        assert link['inputs'] == {test: sha((ROOT/test).read_bytes()), 'entry.cpp': sha((HERE/'entry.cpp').read_bytes())}
        assert set(re.findall(r'^\[FAIL\] (\w+)$', h[label], re.M)) == failed
        assert set(re.findall(r'^\[PASS\] (\w+)$', h[label], re.M)) == selected - failed
        assert f'20 tests, {20-len(failed)} passed, {len(failed)} failed, 0 skipped' in h[label]
    return new, read(parent/'ingress.json')['binary']


def device_checks(native, ingress, https):
    lease = read(HERE/'lease.json')
    start, stop = https['events']
    assert start['event'] == 'lease_acquired' and stop['event'] == 'lease_released'
    assert 0 < stop['monotonic'] - start['monotonic'] < 600 and https['poll_count'] > 0
    assert start['pid'] == stop['pid'] == lease['finished']['pid']
    assert stop['status'] == lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
    assert lease['nvml_session']['worker_reaped'] and lease['nvml_session']['completed_queries'] > 0
    r = https['result']
    pub = read(HERE.parent/'serve-combined-delivery-20261217/issued.json')['publication']
    assert pub['publication_revision'] == r['registered_revision'] == 794
    assert pub['desired'] == 'STOPPED' and r['manifest'] == pub['primary']
    assert pub['engine'] == r['registered_engine'] != r['engine'] == native['engine']
    assert native['protocol'] == r['protocol'] and r['ingress'] == ingress and r['starts'] == 1
    assert r['ports_free'] and r['protected_unchanged'] and len(r['protected']) == pub['protected_files'] == 13
    ledger = https['ledger']
    assert ledger['enabled'] and ledger['event'] == 'server_destroyed' and ledger['peak_bytes'] > 0
    assert not any(ledger[k] for k in ('poisoned', 'entries', 'charged_bytes', 'pending_bytes', 'live_bytes',
                                       'unknown_bytes', 'contract_failures', 'backend_failures'))
    assert r['model_exit'] == 0 and r['business']['status'] == r['status'] == 'PASS'


def semantic(wire, readers, revision, protocol):
    def body(name):
        return json.loads(wire[name+'.request'])

    def reply(name):
        return json.loads(wire[name+'.wire'])

    clip = reply('speech')['choices'][0]['message']['audio']
    spoken = clip['transcript']
    assert spoken == 'Hello, this is a native speech test.' and body('speech')['messages'][0]['content'].endswith(spoken)
    wave = base64.b64decode(clip['data'], validate=True)
    assert wave[:4] == b'RIFF' and wave[8:12] == b'WAVE' and len(wave) > 44
    assert body('foreign') == body('short_json')
    assert reply('foreign')['error']['code'] == 'audio_not_found'
    invalid = body('short_json')
    invalid['messages'][0]['annotations'][0]['url_citation']['end_index'] += 1
    assert body('invalid') == invalid
    assert reply('invalid')['error']['param'] == 'messages[0].annotations[0].url_citation.end_index'
    expected = []
    ids = []
    for tag, name in (('short', 'short_json'), ('long', 'long_sse')):
        short = tag == 'short'
        request = body(name)
        assert body(tag+'_plan') == dict(request=request, include_prompt=True)
        first, question = request['messages']
        assert first['audio'] == {'id': clip['id']} and first['role'] == 'assistant'
        assert first['refusal'] == ('Read only.' if short else None)
        assert question['content'].endswith(json.dumps({'publication_revision': revision}))
        text = first['content'][0]['refusal']
        assert (len(spoken) < len(text)) is short and len(text) != len(spoken) and text.endswith('😀')
        citation, = first['annotations']
        span = citation['url_citation']
        assert (span['start_index'], span['end_index']) == (len(text)-2, len(text))
        plan = reply(tag+'_plan')
        assert plan['protocol_source_sha256'] == protocol
        prompt = plan['prompt']
        assert prompt.count(text) == prompt.count(spoken) == 1
        prefix = text+'\n'+spoken+('\n\nRead only.' if short else '')
        marker = '\n\n[Assistant message annotations (original content character offsets): '
        assert prefix+marker in prompt
        assert json.loads(prompt.split(prefix+marker)[1].split(']<|im_end|>')[0]) == [citation]
        raw = io.BytesIO(wire[name+'.wire'].encode())
        turn = chat.read_json(raw) if short else chat.read_sse(raw)
        assert turn.finish_reason == 'stop' and turn.message['content'] == str(revision)
        assert turn.usage['prompt_tokens'] == plan['prompt_tokens']
        ids.append(turn.id)
        page = reply(tag+'_messages')
        row, user = page['data']
        assert row['audio'] == first['audio'] and row['annotations'] == [citation]
        assert row['content'] is None and row['content_parts'] is None
        assert row['original_content_parts'] == first['content'] and row['refusal'] == (first['refusal'] or text)
        if not short:
            del first['refusal']  # The page lifts the fragment. Restoration removes the redundant field.
        assert chat.restore_stored_messages(turn.id, [page], expected_count=2) == request['messages']
        expected.append(request)
    tags = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
    assert readers == {tag: dict(tag=tag, calls=['GET', 'POST']*2, sent=expected) for tag in tags}
    assert len(set(ids)) == 2
    return ids


def verify():
    assert __debug__
    native, ingress = host_checks()
    https = read(HERE/'https.json.gz')
    device_checks(native, ingress, https)
    result, wire = https['result'], https['wire']
    readers = read(HERE/'sdk.json.gz')
    def check(payload):
        return semantic(payload, readers, result['registered_revision'], native['protocol'])
    first, last = check(wire)
    chat_path = '/v1/chat/completions'
    pre = '/v1/chat/preflight'
    paths = [chat_path, pre, chat_path, chat_path, chat_path, f'{chat_path}/{first}/messages',
             pre, chat_path, f'{chat_path}/{last}/messages']
    names = ['speech', 'short_plan', 'invalid', 'foreign', 'short_json', 'short_messages',
             'long_plan', 'long_sse', 'long_messages']
    for name, path, row in zip(names, paths, result['business']['requests'], strict=True):
        code = {'invalid': 400, 'foreign': 404}.get(name, 200)
        assert row == dict(name=name, path=path, method='GET' if name.endswith('_messages') else 'POST',
                           owner='beta' if name == 'foreign' else 'alpha', actual=code, expected=code,
                           request=sha(wire.get(name+'.request','').encode()), reply=sha(wire[name+'.wire'].encode()))
    # Recheck the content independently of the transport digests and status codes.
    for key, before, after in [
            ('short_plan.wire', '请勿修改原始项目记录。', ''),
            ('long_plan.wire', '只读😀', '转写'),
            ('long_plan.wire', 'Hello, this', 'Hello, Hello, this'),
            ('short_messages.wire', 'Read only.', 'x'),
            ('long_messages.wire', 'audio_', 'different_'),
            ('short_json.wire', '"794"', '"795"'),
            ('foreign.wire', 'audio_not_found', 'other'),
            ('invalid.wire', 'end_index', 'start_index')]:
        changed = wire[key].replace(before, after, 1)
        assert changed != wire[key]
        try:
            check({**wire, key: changed})
        except AssertionError:
            continue
        raise AssertionError('accepted changed evidence '+key)
    print('PASS: 2 prior failures, 20 native + 10 contracts, 9 TLS requests, 6 SDKs, 8 mutations')


if __name__ == '__main__':
    verify()
