"""Replay native program answers and phase mutations using installed SDKs."""
import argparse
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-original-result-recovery-20261219'
BASE = runpy.run_path(str(HERE.parent / 'serve-responses-progress-20261219/verify.py'))


def fixtures():
    original = json.loads(gzip.decompress(BASE['QUERY'].read_bytes()))
    recording = original['answer']
    frames = [json.loads(s.split('data: ')[1]) for s in recording['body'].strip().split('\r\n\r\n')]
    assert len(frames) == 18 and frames[-1]['response'] == json.loads(original['saved']['body'])
    cases = {}

    def add(name, events, old, new, modes=('get', 'stream', 'numeric', 'lookup'), body=recording['request']):
        response = events[-1]['response']
        for mode in modes:
            cut = len(events) - 2 if mode == 'numeric' else 0
            visible = events[cut:-1] if mode == 'lookup' else events[cut:]
            for beta in ([False] if mode == 'lookup' else [False, True]):
                key = name + '/' + mode + ('-beta' if beta else '')
                assert key not in cases
                cases[key] = dict(body=body, rid=response['id'], saved=json.dumps(response),
                                  mode=mode, beta=beta, wire=BASE['wire'](visible, cut),
                                  after=cut-1 if cut else None, last=len(events)-1, old=old, new=new)

    def phased(phase):
        copy = deepcopy(frames)
        for item in (copy[4]['item'], copy[-2]['item'], copy[-1]['response']['output'][1]):
            item['phase'] = phase
        return copy

    add('original', frames, 'answer', 'answer')
    add('null-phase', phased(None), 'answer', 'answer')
    add('final', phased('final_answer'), 'answer', 'answer')
    add('note-only', phased('commentary'), 'answer', 'rejected')
    add('invalid', phased('working'), 'answer', 'rejected')
    add('wrong-type', phased({}), 'answer', 'rejected')
    for label, terminal in [('changed', 'final_answer'), ('cleared', None), ('missing', '')]:
        copy = phased('commentary')
        end = copy[-1]['response']['output'][1]
        if terminal:
            end['phase'] = terminal
        elif terminal is None:
            end['phase'] = None
        else:
            del end['phase']
        add(label, copy, 'answer', 'rejected', ('stream', 'numeric', 'lookup'))
    copy = phased('final_answer')
    copy[4]['item']['phase'] = 'commentary'
    add('changed-while-open', copy, 'answer', 'rejected', ('stream',))
    add('unseen-open', copy, 'answer', 'answer', ('numeric',))
    copy = phased('final_answer')
    del copy[4]['item']['phase']
    add('late-phase', copy, 'answer', 'answer', ('stream', 'lookup'))

    # Make a second, distinct, structurally valid JSON message before the answer.
    copy = phased('final_answer')
    prefix = phased('commentary')[4:-1]
    prefix[0]['item']['id'] = prefix[-1]['item']['id'] = 'msg_update'
    for event in prefix:
        if 'item_id' in event:
            event['item_id'] = 'msg_update'
    assert prefix[8]['delta'] == '2'
    prefix[8]['delta'] = '1'
    note = '{"revision": 791}'
    prefix[-3]['text'] = prefix[-2]['part']['text'] = prefix[-1]['item']['content'][0]['text'] = note
    for event in copy[4:-1]:
        event['output_index'] = 2
    copy[-1]['response']['output'].insert(1, prefix[-1]['item'])
    mixed = copy[:4] + prefix + copy[4:]
    add('update-and-final', mixed, 'rejected', 'answer')
    mixed = deepcopy(mixed)
    mixed[-1]['response']['output'][-1]['content'] = [dict(type='refusal', refusal='Declined')]
    add('update-and-refusal', mixed, 'rejected', 'completed', ('get',))
    for name, field, value in [('bad-created', 'created_at', []), ('bad-completed', 'completed_at', {}),
                               ('numeric', 'completed_at', 123.5), ('nullable', 'completed_at', None)]:
        copy = phased('final_answer')
        copy[-1]['response'][field] = value
        add(name, copy, 'answer', 'rejected' if name.startswith('bad-') else 'answer')
    copy = deepcopy(frames)
    copy[1]['response']['created_at'] = {}
    add('bad-progress', copy, 'answer', 'rejected', ('stream',))

    for status in ('incomplete', 'failed', 'cancelled'):
        copy = phased('commentary')
        terminal = copy[-1]
        terminal['type'] = 'response.' + status
        terminal['response'].update(status=status, completed_at=None,
                                    error=dict(code='server_error', message='fixture') if status == 'failed' else None,
                                    incomplete_details=dict(reason='max_output_tokens') if status == 'incomplete' else None)
        modes = ('get', 'lookup') if status == 'cancelled' else ('get', 'lookup', 'stream')
        add(status, copy, status, status, modes)
        changed = deepcopy(copy)
        changed[-1]['response']['output'][-1]['phase'] = 'final_answer'
        add(status + '-changed', changed, status, 'rejected', tuple(m for m in modes if m != 'get'))

    body, flow = BASE['tool']('function')
    tool = flow[-1]['response']
    add('waiting', flow, 'tool', 'tool', ('get',), body)
    tool['output'].insert(0, prefix[-1]['item'])
    add('update-and-tool', flow, 'tool-and-commentary', 'tool', ('get',), body)
    return cases


def collect(sdk, directory):
    data = json.dumps(fixtures())
    result = {}
    for version, stage in (('old', PRIOR), ('new', HERE)):
        root = directory / version
        proof = json.loads((stage / 'readback.json').read_bytes())
        assert all(sha256((root / p).read_bytes()).hexdigest() == digest
                   for p, digest in proof['files'].items())
        result[version] = {}
        for tag in BASE['TAGS']:
            cmd = ([sdk[tag], '-IB', HERE / 'read.py', root] if tag.startswith('python-')
                   else ['node', HERE / 'read.mjs', root, sdk[tag]])
            run = subprocess.run(cmd, text=True, input=data, capture_output=True, timeout=60)
            if run.returncode:
                raise RuntimeError(f'{tag} {version}: {run.stderr}')
            row = json.loads(run.stdout)
            assert row.pop('tag') == tag
            result[version][tag] = row
    return result


def project_cases(sdk=None, directory=None):
    python = [tag for tag in BASE['TAGS'] if tag.startswith('python-')]
    records = json.loads((HERE / 'project.json').read_bytes())
    assert set(records) == set(python)
    creates = ['POST', 'POST']
    resume = creates + ['GET']
    expected = {
        'mismatch': ['unmatched', False, 0, []],
        'omitted': [792, True, 1, creates],
        'null': [792, True, 1, creates],
        'explicit': [792, True, 1, creates],
        'commentary': ['rejected', False, 1, creates],
        'change': ['conflict', False, 1, resume],
        'update': [792, True, 1, resume],
        'child': ['rejected', False, 1, resume],
        'two': ['rejected', False, 1, resume],
    }
    for tag in python:
        assert records[tag] == expected
        if sdk:
            actual = subprocess.check_output([sdk[tag], '-IB', HERE / 'project.py', directory], timeout=30)
            assert json.loads(actual) == {tag: expected}
    print('36 source example checks with standalone readers, including 16 interrupted operations')


def verify_host():
    host = json.loads((HERE / 'host.json').read_bytes())
    assert host['arch'] == 'aarch64' and 'Thor' in host['model']
    rows = json.loads((HERE / 'storage.json').read_bytes())
    start = ['call-create', 'answer-create']
    cut = ['cut', ['cut', start], False, 32]
    get = ['answer-get']
    end = [['change', ['conflict', get], False, 200],
           ['append', [792, get], True, 368], ['local', [792, []], True, 368]]
    assert rows == {
        'late-terminal': [['terminal', 76, False, 200], ['busy', ['busy', []], False, 200], *end],
        'late-get': [cut, ['get', 76, False, 200], *end],
        'partial': [cut, ['tear', 77, False, 42], ['append', ['damaged', []], False, 42]],
        'truncated': [cut, ['note', ['rejected', get], False, 200],
                      ['change', ['damaged', []], False, 32]],
        'upgraded-missing': [['v2-cut', ['cut', start], False, None],
                             ['note', ['rejected', get], False, 200],
                             ['change', ['damaged', []], False, None]],
        'legacy': [['v2-cut', ['cut', start], False, None],
                   ['recover', [792, get], True, 200], ['local', [792, []], True, 200]],
        'legacy-proof': [['v2-success', [792, start], True, None], ['local', [792, []], True, None]],
    }
    print('Thor: 24 processes, 7 one-read operations, two synced exits, torn write, truncation and loss')


def verify(result):
    old = json.loads((PRIOR / 'readback.json').read_bytes())
    first = json.loads((HERE / 'first-readback.json').read_bytes())
    new = json.loads((HERE / 'readback.json').read_bytes())
    for proof in (first, new):
        assert proof['previous_archive_sha256'] == old['final_archive_sha256']
        assert old['files'].keys() == proof['files'].keys() and len(proof['files']) == 8
        changed = {p for p in proof['files'] if proof['files'][p] != old['files'][p]}
        assert changed == set(proof['changed']) == {
            'tools/serve_responses/stream_client.py', 'tools/serve_responses/stream_client.mjs'}
    initial = json.loads(gzip.decompress((HERE / 'first.json.gz').read_bytes()))
    assert initial['old'] == result['old']
    assert set(result) == set(initial) == {'old', 'new'}
    cases = fixtures()
    assert len(cases) == 127 and sum(c['old'] != c['new'] for c in cases.values()) == 72
    assert sum(c['beta'] for c in cases.values()) == 53
    misses = 0
    for version, clients in result.items():
        assert set(clients) == set(initial[version]) == set(BASE['TAGS'])
        for tag, modes in clients.items():
            expected_modes = {'sync', 'asynchronous'} if tag.startswith('python-') else {'node'}
            assert set(modes) == set(initial[version][tag]) == expected_modes
            for mode, records in modes.items():
                previous = initial[version][tag][mode]
                assert records.keys() == previous.keys() == cases.keys()
                for key, row in records.items():
                    case = cases[key]
                    path = case['mode']
                    status = case[version]
                    sent = [path != 'get']
                    if path == 'lookup' and not (version == 'new' and key in ('invalid/lookup', 'wrong-type/lookup')):
                        sent.append(False)
                    terminal = path in ('numeric', 'stream') and status != 'rejected'
                    position = None if path == 'get' else case['after'] if path == 'numeric' else 1
                    if terminal:
                        position = case['last']
                    elif version == 'new' and key.startswith('bad-progress/'):
                        position = 0
                    assert row == [sent, status, terminal, position], (version, tag, mode, key, row)
                    if version == 'new' and tag == 'python-2.8.1' and key.startswith('bad-completed/'):
                        assert previous[key] == result['old'][tag][mode][key] != row
                        misses += 1
                    else:
                        assert previous[key] == row
    assert misses == 14
    print('1270 pairs, 720 corrected, 14 first-candidate misses fixed, 530 beta pairs')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    sdk = json.loads(args.sdk.read_bytes()) if args.sdk else None
    verify_host()
    project_cases(sdk, args.directory)
    if args.sdk:
        observations = collect(sdk, args.directory)
        args.output.write_text(json.dumps(observations, separators=(',', ':')) + '\n')
    else:
        observations = json.loads(gzip.decompress((HERE / 'observation.json.gz').read_bytes()))
    verify(observations)
