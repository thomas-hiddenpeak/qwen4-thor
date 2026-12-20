"""Check the two stored conversations, lease, accounting and six SDK transcripts offline."""
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.project_tasks.store import digest

ISSUE = HERE.parent / 'serve-combined-delivery-20261217'


def load(path):
    return json.loads(path.read_bytes())


def read(name):
    return json.loads(gzip.decompress((HERE/(name+'.json.gz')).read_bytes()))


def pin(path):
    return sha256(path.read_bytes()).hexdigest()


def verify(data):
    r = data['result']
    pub = load(ISSUE/'issued.json')['publication']
    package = load(ISSUE/'registration/packages.json')['primary']
    reader = load(HERE.parent/'serve-reference-message-lookup-20261220/readback.json')
    assert r['reader'] == reader['files']['tools/serve_responses/stream_client.py']
    assert len(reader['files']) == 8
    for name, expected in reader['files'].items():
        assert pin(ROOT/name) == expected
    assert set(r['sources']) == {'tools/examples/response_project_receipt.py',
                                 'tools/examples/js/response_project_receipt.mjs',
                                 'tools/examples/js/response_project_store.py'}
    assert r['program'] == r['sources']['tools/examples/response_project_receipt.py']
    for name, expected in r['sources'].items():
        assert pin(ROOT/name) == expected
    assert r['revision'] == pub['publication_revision'] == 794
    assert r['manifest'] == pub['primary'] == package['manifest_sha256']
    assert r['engine'] == pub['engine'] == package['binary'] and r['ingress'] == package['ingress_sha256']
    assert r['protected'] == pub['protected_files'] == 13 and r['unchanged'] and r['ports_free']
    assert r['status'] == 'OBSERVED' and r['exit'] == 0 and r['credentials_removed']
    assert r['starts'] == 1 and len(set(r['gateways'])) == len(r['gateways']) == 2
    lease = load(HERE/'lease.json')
    assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
    verify_lease_samples(lease, data['queries'])
    assert {tuple(q['pids']) for q in data['queries']} == {(), (r['pid'],)}
    events = data['events']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == 'COMPLETED' and 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 360
    samples = [e for e in events if e['event'] in ('preflight', 'monitor')]
    assert len(samples) > 1 and all(not e['conflicts'] and not e['unreadable_processes'] for e in samples)
    ledger = data['ledger']
    assert ledger['enabled'] and ledger['event'] == 'server_destroyed' and not any(ledger[k] for k in (
        'poisoned', 'entries', 'charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes',
        'backend_failures', 'contract_failures'))

    assert r['receipt']['lookup_field'] == 'q4t_replay_only' and r['receipt']['lookup_value'] is True
    assert r['receipt']['requires_store'] and r['receipt']['header'] == 'Idempotency-Key'
    actions = r['actions']
    assert len({a['pid'] for a in actions}) == len(actions) == 8
    assert [a['sdk'] for a in actions] == ['python-2.8.1', 'node-6.34.0', 'node-7.47.0', 'python-2.33.0',
                                          'python-3.42.1', 'node-7.47.0', 'node-6.34.0', 'python-3.55.1']
    assert all(a['code'] == 0 and a['gateway'] == r['gateways'][i//4] for i, a in enumerate(actions))
    assert sum('key' in row for a in actions for row in a['rows']) == r['chat_requests'] == 8
    source = dict(publication_revision=794, sha256=pin(ISSUE/'issued.json'),
                  citation='[docs/evidence/serve-combined-delivery-20261217/issued.json:L4-L6]')
    ids, keys = [], set()
    for typed, name in ((False, 'ordinary'), (True, 'typed')):
        group = [a for a in actions if a['typed'] is typed]
        assert [a['name'] for a in group] == ['cut', 'drop', 'resume', 'local']
        assert [a['reads'] for a in group] == [[], ['open', 'close'], [], []]
        (first, sse, cut), (lookup, stream, answer, wire, drop), (again, mime, done), (local,) = [
            a['rows'] for a in group]
        assert sse == stream == dict(http=200, mime='text/event-stream')
        assert wire == mime == dict(http=200, mime='application/json')
        assert cut['interruption'] == 'cut' and drop == dict(interruption='drop')
        op = r['operations'][name]
        intent, claim, saved = op['intent'], op['claim'], op['result']
        assert intent['version'] == 'chat-release-v3'
        assert intent.get('answer_format') == ('json_schema' if typed else None)
        assert intent['sha256'] == source['sha256'] and intent['record'] == str((ISSUE/'issued.json').relative_to(ROOT))
        assert claim['intent'] == digest(intent) and saved['claim'] == digest(claim)
        assert saved['source'] == source and op['accepted'] is True
        assert first == dict(intent['call'], retries=0)
        assert answer == dict(body=saved['body'], key=intent['answer_key'], retries=0)
        for send, replay in ((first, lookup), (answer, again)):
            assert send['body']['store'] is True and 'q4t_replay_only' not in send['body']
            assert replay == dict(send, body=dict(send['body'], q4t_replay_only=True))
            keys.add(send['key'])
        assert first['body']['stream'] is True and answer['body']['stream'] is False
        assert first['key'].endswith('-call') and answer['key'] == first['key'][:-5]+'-answer'
        assert answer['body']['tool_choice'] == 'none'
        assert ('response_format' in answer['body']) is typed
        if typed:
            schema = dict(type='object', required=['publication_revision'],
                          properties={'publication_revision': {'type': 'integer'}}, additionalProperties=False)
            assert answer['body']['response_format'] == dict(type='json_schema', json_schema=dict(
                name='release', strict=True, schema=schema))
        tool, final = claim['completion_id'], op['completion']
        ids.extend([tool, final])
        prefix = cut['prefix'].splitlines()
        assert len(prefix) == 2 and not prefix[-1] and json.loads(prefix[0][6:])['id'] == tool
        assert op['events'].strip().endswith('data: [DONE]')
        frames = [json.loads(line[6:]) for line in op['events'].splitlines() if line and line != 'data: [DONE]']
        assert all(frame['id'] == tool for frame in frames)
        call_id = 'call_'+tool+'_0'
        call = dict(id=call_id, type='function', function=dict(name='read_release_record', arguments='{}'))
        tool_choice, = r['replies'][tool]['choices']
        answer_choice, = r['replies'][final]['choices']
        assert tool_choice['finish_reason'] == 'tool_calls' and tool_choice['message']['tool_calls'] == [call]
        assert claim['message'] == digest(tool_choice['message']) and claim['call_id'] == call_id
        assert answer['body']['messages'][-3] == tool_choice['message']
        assert answer['body']['messages'][-2] == dict(role='tool', tool_call_id=call_id,
                                                      content='{"publication_revision": 794}')
        assert answer_choice['finish_reason'] == 'stop'
        assert answer_choice['message'] == dict(role='assistant', content='{"publication_revision": 794}'
                                                 if typed else '794')
        proof = dict(source, completion_id=final, call_id=call_id)
        assert done == local == dict(proof=proof) and group[-1]['sync'] == proof
        assert op['tip']['sha256'] == digest(op['tip']['value'])
        assert op['final'] == dict(answer=proof, history=op['tip']['value']['digest'], result=digest(saved))
    assert len(keys) == len(set(ids)) == len(r['replies']) == 4
    assert [re.search(r' id=(chatcmpl-auto-[a-f0-9]{32}) event=end ', line)[1] for line in data['ends']] == ids
    for line in data['ends']:
        assert ' released=1 ' in line and ' outcome=success ' in line and ' reason=completed ' in line
    snapshots = r['observations']
    assert len(snapshots) == 9
    for i, row in enumerate(snapshots):
        charged = ids[:min(i, 4)]
        usage = [r['replies'][key]['usage'] for key in charged]
        assert not any(row['beta'].values()) and not row['owned'] and not row['running']
        assert row['prompt'] == sum(u['prompt_tokens'] for u in usage)
        assert row['generated'] == sum(u['completion_tokens'] for u in usage)
        assert row['alpha'] == dict(admitted=len(charged), reserved=0,
                                    tokens=sum(u['total_tokens'] for u in usage))
    assert snapshots[-1]['alpha']['tokens'] == 1231


def main():
    assert __debug__
    data = read('observation')
    verify(data)
    first = read('driver-preflight')
    assert first['exit']['status'] == first['events'][-1]['status'] == 'COMMAND_FAILED'
    assert 'lease_inherited_by_child' not in first['exit']
    tests = read('contracts')
    assert set(tests) == {a['sdk'] for a in data['result']['actions']}
    for sdk, output in tests.items():
        if sdk.startswith('node'):
            assert '# pass 4\n# fail 0' in output and output.count(' - Chat ') == 4
        else:
            assert 'Ran 4 tests' in output and output.endswith('OK\n')
            assert output.count('AsyncChatTests.test_') == 4
    for corrupt in (
        lambda r: r['actions'][1]['rows'][0]['body'].pop('q4t_replay_only'),
        lambda r: r['actions'][3]['rows'][0].update(key='other'),
        lambda r: r['actions'][3]['reads'].append('open'),
        lambda r: r['actions'][4]['rows'][0]['body'].update(store=False),
        lambda r: r['actions'][5]['rows'][0]['proof'].update(publication_revision=792),
        lambda r: r['actions'][6]['rows'][0]['body']['response_format']['json_schema'].update(strict=False),
        lambda r: r['observations'][-1]['alpha'].update(tokens=1232),
        lambda r: r['observations'][-1]['beta'].update(tokens=1),
    ):
        changed = deepcopy(data)
        corrupt(changed['result'])
        try:
            verify(changed)
        except AssertionError:
            continue
        raise AssertionError('altered Chat evidence passed')
    print('Chat release lookup: 2 formats, 8 requests, 4 turns, 2 reads, 1231 tokens, 24 SDK tests, 8 controls')


if __name__ == '__main__':
    main()
