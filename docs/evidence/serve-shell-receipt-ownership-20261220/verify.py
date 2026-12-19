"""Compare two verified standalone readers over stored Thor shell events. No live calls."""
import argparse
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-structured-phase-20261219'
ARCHIVE = HERE.parent / 'serve-shell-file-citations-20261216/http.json.gz'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
FORMAT = dict(type='json_schema', name='answer', strict=True, schema=dict(
    type='object', properties=dict(answer=dict(type='integer')), required=['answer'], additionalProperties=False))
TEXT = '{"answer":42}'


def parse(raw):
    return [json.loads(s[6:]) for s in raw.splitlines() if s.startswith('data: ')]


def typed(original, omit):
    """Change the final text, removing whole items AND all corresponding events."""
    events = []
    delta = False
    for event in deepcopy(original):
        t = event['type']
        if 'response' in event:
            response = event['response']
            response['text']['format'] = FORMAT
            if response['output']:
                response['output'] = [v for i, v in enumerate(response['output']) if i not in omit]
                response['output'][-1]['content'][0].update(text=TEXT, annotations=[])
        if 'output_index' in event:
            i = event['output_index']
            if i in omit:
                continue
            event['output_index'] -= sum(x < i for x in omit)
        if t == 'response.output_text.annotation.added':
            continue
        if t == 'response.output_text.delta':
            if delta:
                continue
            delta = True
            event['delta'] = TEXT
        elif t == 'response.output_text.done':
            event['text'] = TEXT
        elif t == 'response.content_part.done':
            event['part'].update(text=TEXT, annotations=[])
        elif t == 'response.output_item.done' and event['item']['type'] == 'message':
            event['item']['content'][0].update(text=TEXT, annotations=[])
        event['sequence_number'] = len(events)
        events.append(event)
    return events


def fixtures():
    cases = {}
    raw = json.loads(gzip.decompress(ARCHIVE.read_bytes()))['wire']

    def add(name, body, events, expected, bad=False):
        resource = events[-1]['response']
        for path in ('get', 'stream', 'numeric', 'lookup'):
            cut = len(events) - 2 if path == 'numeric' else 0
            visible = events[cut:-1] if path == 'lookup' else events[cut:]
            wire = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n' for e in visible)
            for beta in ([False] if path == 'lookup' else [False, True]):
                key = name + '/' + path + ('-beta' if beta else '')
                assert key not in cases
                cases[key] = dict(mode=path, beta=beta, body=body, rid=resource['id'], wire=wire,
                                  saved=json.dumps(resource), after=cut-1 if cut else None, last=len(events)-1,
                                  old=expected, new='rejected' if bad else expected)

    for tag, index in [('direct', 0), ('program', 1)]:
        request = json.loads(raw[tag + '.json'])
        frames = parse(raw[tag + '.wire'])
        assert frames == parse(raw[tag + '-replay.wire'])
        assert frames[-1]['response'] == json.loads(raw[tag + '-stored.wire'])
        assert [e['sequence_number'] for e in frames] == list(range(len(frames)))
        add(tag + '-original', request, frames, 'completed')
        body = dict(request, text=dict(format=FORMAT))
        add(tag + '-typed', body, typed(frames, []), 'answer')
        add(tag + '-orphan', body, typed(frames, [index]), 'answer', True)
        for status in ('failed', 'incomplete'):
            for bad in (False, True):
                events = typed(frames, [index] if bad else [])
                events[-1]['type'] = 'response.' + status
                events[-1]['response'].update(
                    status=status, completed_at=None,
                    error=dict(code='server_error', message='fixture') if status == 'failed' else None,
                    incomplete_details=dict(reason='max_output_tokens') if status == 'incomplete' else None)
                add(tag + '-' + status + ('-orphan' if bad else ''), body, events, status, bad)
        if tag == 'program':
            parent, call = frames[-1]['response']['output'][:2]
            resumed = typed(frames, [0, 1])
            add('prior', dict(body, input=[parent, call]), resumed, 'answer')
            for key, item in (
                    ('other', dict(call, call_id='other')),
                    ('count', dict(call, action=dict(call['action'], commands=['one', 'two']))),
                    ('limit', dict(call, action=dict(call['action'], max_output_length=99)))):
                add('prior-' + key, dict(body, input=[parent, item]), resumed, 'answer', True)
        # Independent-review counterexamples. Keep histories and terminal
        # inventories consistent with the events supplied for every suffix.
        if tag == 'direct':
            local = dict(body, tools=[dict(type='shell', environment=dict(type='local'))])
            add('explicit-local', local, typed(frames, []), 'answer', True)
            changed = dict(body, tools=[dict(type='shell', environment=dict(
                type='container_reference', container_id='other'))])
            failure = typed(frames, [])
            failure[-1]['type'] = 'response.failed'
            failure[-1]['response'].update(status='failed', completed_at=None,
                                           error=dict(code='server_error', message='fixture'))
            add('failed-owner', changed, failure, 'failed', True)
            # The old reader already saw this container conflict on item.added.
            for path in ('stream', 'stream-beta', 'lookup'):
                cases['failed-owner/' + path]['old'] = 'rejected'
        else:
            changed = deepcopy(body)
            changed['tools'][1]['environment'] = dict(type='container_reference', container_id='other')
            add('new-program-owner', changed, typed(frames, []), 'answer', True)
            add('conflicting-declaration', dict(changed, input=[parent, call]), resumed, 'answer', True)
            sealed = deepcopy(resumed)
            for frame in sealed:
                if 'response' in frame:
                    frame['response']['tools'] = body['tools'][:1]
            add('sealed-workspace', dict(body, input=[parent, call], tools=body['tools'][:1]), sealed, 'answer')
            receipt = frames[-1]['response']['output'][2]
            wrong = dict(receipt, caller=dict(type='program', caller_id='other'))
            add('wrong-consumer', dict(body, input=[parent, call, wrong]), typed(frames, [0, 1, 2]), 'answer', True)
            earlier = dict(call, call_id='earlier', id='earlier_call',
                           environment=dict(type='container_reference', container_id='other'))
            settled = dict(receipt, call_id='earlier', id='earlier_result')
            add('workspace-changed', dict(body, input=[parent, earlier, settled]), typed(frames, [0]), 'answer', True)
            add('parent-after-child', dict(body, input=[call, parent]), resumed, 'answer', True)
            add('missing-child', dict(body, input=[parent, call]), typed(frames, [0, 1, 2]), 'answer', True)
            add('exact-integer', dict(body, input=[parent, dict(call, action=dict(call['action'], timeout_ms=50.0))]),
                resumed, 'answer')
            duplicate = typed(frames, [])
            for event in duplicate:
                if event.get('output_index') in (1, 2) and 'item' in event:
                    event['item']['call_id'] = parent['call_id']
            for item in duplicate[-1]['response']['output'][1:3]:
                item['call_id'] = parent['call_id']
            add('parent-id-reused', body, duplicate, 'answer', True)
            orphan = typed(frames, [0, 3])
            orphan[-1]['type'] = 'response.failed'
            orphan[-1]['response'].update(status='failed', completed_at=None,
                                         error=dict(code='server_error', message='fixture'))
            add('failed-parent', body, orphan, 'failed', True)
    return cases


def collect(sdk, directory):
    data = json.dumps(fixtures())
    results = {}
    for version, stage in (('old', PRIOR), ('new', HERE)):
        root = directory / version
        proof = json.loads((stage / 'readback.json').read_bytes())
        assert all(sha256((root / p).read_bytes()).hexdigest() == digest
                   for p, digest in proof['files'].items())
        results[version] = {}
        for tag in TAGS:
            cmd = ([sdk[tag], '-IB', HERE / 'read.py', root] if tag.startswith('python-')
                   else ['node', HERE / 'read.mjs', root, sdk[tag]])
            run = subprocess.run(cmd, input=data, text=True, capture_output=True, timeout=60)
            if run.returncode:
                raise RuntimeError(f'{tag} {version}: {run.stderr}')
            row = json.loads(run.stdout)
            assert row.pop('tag') == tag
            results[version][tag] = row
    return results


def verify(results):
    prior = json.loads((PRIOR / 'readback.json').read_bytes())
    proof = json.loads((HERE / 'readback.json').read_bytes())
    assert proof['previous_archive_sha256'] == prior['final_archive_sha256']
    assert prior['files'].keys() == proof['files'].keys() and len(proof['files']) == 8
    assert {p for p, digest in proof['files'].items() if prior['files'][p] != digest} == set(proof['changed']) == {
        'tools/serve_responses/stream_client.py', 'tools/serve_responses/stream_client.mjs'}
    cases = fixtures()
    assert len(cases) == 210 and sum(c['old'] != c['new'] for c in cases.values()) == 130
    assert sum(c['beta'] for c in cases.values()) == 90
    assert set(results) == {'old', 'new'}
    for version, clients in results.items():
        assert set(clients) == set(TAGS)
        for tag, modes in clients.items():
            expected_modes = {'sync', 'asynchronous'} if tag.startswith('python-') else {'node'}
            assert set(modes) == expected_modes
            for mode, records in modes.items():
                assert records.keys() == cases.keys()
                for key, row in records.items():
                    c = cases[key]
                    path = c['mode']
                    state = c[version]
                    terminal = path in ('numeric', 'stream') and state != 'rejected'
                    position = None if path == 'get' else c['after'] if path == 'numeric' else 1
                    reads = [True, False] if path == 'lookup' and key != 'failed-owner/lookup' else [path != 'get']
                    if version == 'new' and key.startswith('wrong-consumer/'):
                        # The conflicting prior receipt fails on entry, before the first event.
                        reads, position = [path != 'get'], c['after']
                    expected = [reads, state, terminal, c['last'] if terminal else position]
                    assert row == expected, (version, tag, mode, key, row, expected)
    print('2100 pairs, 1300 corrected, 800 preserved, 900 beta, 290 old / 280 new same-ID lookups')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if not args.sdk and (args.directory or args.output):
        parser.error('Supply --sdk to collect observations')
    if args.sdk:
        if not args.directory:
            parser.error('Supply extracted reader directories')
        results = collect(json.loads(args.sdk.read_bytes()), args.directory)
        verify(results)
        if args.output:
            with args.output.open('xb') as target:
                target.write(gzip.compress(json.dumps(results, separators=(',', ':')).encode(), mtime=0))
        else:
            assert results == json.loads(gzip.decompress((HERE / 'observed.json.gz').read_bytes()))
    else:
        verify(json.loads(gzip.decompress((HERE / 'observed.json.gz').read_bytes())))
