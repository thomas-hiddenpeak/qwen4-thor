"""Compare terminal diagnostics without executing calls or contacting a server."""
import argparse
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-responses-progress-20261219'
BASE = runpy.run_path(str(PRIOR / 'verify.py'))
NATIVE = HERE.parent / 'serve-responses-core-20261108/cpu-output-01/responses'
CUSTOM = HERE.parent / 'serve-tool-identity-cpu-20261112/fixtures'


def fixtures():
    cases = {}

    def add(name, body, frames, *, saved=None, after=None, conflict=False):
        start = 0 if after is None else after + 1
        final = saved or frames[-1]['response']
        first_output = next(i for i, event in enumerate(frames)
                            if event['type'] == 'response.output_item.added')
        cases[name] = dict(rid=final['id'], state=final['status'], body=body,
                           wire=BASE['wire'](frames[start:], start), after=after,
                           saved=json.dumps(saved) if saved else None,
                           final=len(frames) - 1, previous=after if after is not None else first_output - 1,
                           conflict=conflict)

    for source in ('partial', 'failure'):
        wire = (NATIVE / (source + '.wire')).read_text()
        events = [json.loads(frame.split('data: ')[1]) for frame in wire.strip().split('\n\n')]
        assert [e['sequence_number'] for e in events] == list(range(len(events)))
        if source == 'failure':
            error = events[-1]['response']['error']
            assert error['code'] == 'explicit_cancel'
            error.update(type=error['code'], code='server_error')
        add(source, {'stream': True}, events)
        wrong = deepcopy(events)
        assert wrong[3]['type'] == 'response.function_call_arguments.delta'
        wrong[3]['delta'] = '['
        add(source + '-changed', {'stream': True}, wrong, conflict=True)

    # Public custom items have no status. Preserve the original projected
    # stream, including the Chinese input and the separate queue event.
    request = dict(stream=True, tools=[dict(type='custom', name='lookup')])
    for ending in ('cancel', 'fail', 'incomplete'):
        path = CUSTOM / ('custom-projection-' + ending)
        wire = gzip.decompress(path.with_suffix('.wire.gz').read_bytes()).decode()
        frames = [json.loads(frame.split('data: ')[1]) for frame in wire.strip().split('\r\n\r\n')]
        assert [e['sequence_number'] for e in frames] == list(range(len(frames)))
        resource = json.loads(path.with_suffix('.json').read_bytes())
        assert 'status' not in resource['output'][0]
        assert all('status' not in frame['item'] for frame in frames if 'item' in frame)
        if ending == 'cancel':
            add('native-cancel', request, frames, saved=resource)
            continue
        assert frames[-1]['response'] == resource
        if ending == 'fail':
            error = frames[-1]['response']['error']
            assert error['code'] == 'worker_failed'
            error.update(type=error['code'], code='server_error')
            add('native-fail', request, frames)
            continue
        assert frames[4]['type'] == 'response.custom_tool_call_input.delta'
        for after in (None, 3, 4):
            name = 'native-incomplete-' + str(after)
            add(name, request, frames, after=after)
            wrong = deepcopy(frames)
            if after == 4:
                wrong[-1]['response']['output'][0]['call_id'] = 'changed'
            else:
                wrong[4]['delta'] = wrong[4]['delta'][:-1]
            add(name + '-changed', request, wrong, after=after, conflict=True)

    for kind, field in (('function', 'arguments'), ('custom', 'input')):
        body, events = BASE['tool'](kind)
        item = events[-1]['response']['output'][0]
        for status, details in (
                ('failed', dict(error=dict(code='server_error', message='fixture'))),
                ('incomplete', dict(incomplete_details=dict(reason='max_output_tokens'))),
                ('cancelled', {})):
            name = kind + '-' + status
            final = dict(events[-1]['response'], status=status, **details)
            end = dict(type='response.' + status, response=final)
            partial = dict(item, status='incomplete', **{field: '{"path":'})
            prefix = events[:3] + [dict(events[3], delta=partial[field])]
            lookup = dict(final, output=[dict(partial, **{field: '{"path":"docs/'})])
            add(name + '-lookup', body, prefix, saved=lookup)
            add(name + '-foreign', body, prefix, saved=dict(final, output=[dict(partial, id='other')]),
                conflict=True)
            add(name + '-changed-prefix', body, prefix,
                saved=dict(final, output=[dict(partial, **{field: '{"other":'})]), conflict=True)
            if status == 'cancelled':
                continue  # The native journal has no response.cancelled event.
            rows = prefix + ([dict(events[-2], item=partial)] if status == 'incomplete' else [])
            add(name + '-open', body, rows + [dict(end, response=dict(final, output=[partial]))])
            add(name + '-closed', body, events[:-1] + [end])
            add(name + '-numeric', body, events[:-1] + [end], after=2)
            for key, output in (('drop', []), ('rename', [dict(item, name='other')]),
                                ('identity', [dict(item, call_id='foreign')]),
                                ('overwrite', [dict(item, **{field: 'altered'})]),
                                ('status', [dict(item, status='incomplete')])):
                altered = dict(end, response=dict(final, output=output))
                add(name + '-' + key, body, events[:-1] + [altered],
                    after=2 if key == 'overwrite' else None, conflict=True)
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


def verify(result):
    before, after = [json.loads((d / 'readback.json').read_bytes()) for d in (PRIOR, HERE)]
    assert before['final_archive_sha256'] == after['previous_archive_sha256']
    assert before['files'].keys() == after['files'].keys()
    changed = {p for p, digest in after['files'].items() if digest != before['files'][p]}
    assert changed == set(after['changed']) == {
        'tools/serve_responses/stream_client.py', 'tools/serve_responses/stream_client.mjs'}
    cases = fixtures()
    first = json.loads(gzip.decompress((HERE / 'first-candidate.json.gz').read_bytes()))
    assert first['old'] == result['old']
    assert set(result) == {'old', 'new'}
    for version, clients in result.items():
        assert set(clients) == set(BASE['TAGS'])
        for tag, modes in clients.items():
            assert set(modes) == ({'sync', 'asynchronous'} if tag.startswith('python-') else {'node'})
            for mode, rows in modes.items():
                assert rows.keys() == cases.keys()
                for name, case in cases.items():
                    row = rows[name]
                    reject = case['conflict'] and (version == 'new' or case['state'] == 'cancelled')
                    terminal = not reject and not case['saved']
                    assert row['state'] == ('rejected' if reject else case['state']), (version, tag, name, row)
                    assert row['terminal'] is terminal and row['calls'] == [], (tag, name, row)
                    assert row['sequence'] == case['final' if terminal else 'previous'], (tag, name, row)
                    assert row['reads'] == ([True, False] if case['saved'] else [True]), (tag, name, row)
                    if version == 'new' and (not reject or case['state'] == 'cancelled'):
                        assert row == result['old'][tag][mode][name], (tag, name, row)
                    if version == 'new':
                        prior = first['new'][tag][mode][name]
                        if name in ('native-incomplete-None', 'native-incomplete-3'):
                            assert prior == dict(row, terminal=False, state='rejected', sequence=case['previous'])
                        else:
                            assert prior == row
    fixes = sum(c['conflict'] and c['state'] != 'cancelled' for c in cases.values())
    print(f'{len(cases)*10} pairs, {fixes*10} corrected, no calls dispatched')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.sdk:
        observations = collect(json.loads(args.sdk.read_bytes()), args.directory)
        args.output.write_text(json.dumps(observations, separators=(',', ':')) + '\n')
    else:
        observations = json.loads(gzip.decompress((HERE / 'observation.json.gz').read_bytes()))
    verify(observations)
