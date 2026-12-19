"""Replay partial shell and interpreter calls across failed, incomplete and cancelled responses."""
import argparse
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import tarfile

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-shell-receipt-ownership-20261220'
BASE = runpy.run_path(str(PRIOR / 'verify.py'))
TAGS = BASE['TAGS']
INTERPRETER = HERE.parent / 'serve-responses-interpreter-visibility-20261209/responses.tar.gz'


def fixtures():
    raw = json.loads(gzip.decompress(BASE['ARCHIVE'].read_bytes()))['wire']
    cases = {}

    def add(name, body, events, mode, resource, *, cut=0, conflict=False):
        frames = events[cut:]
        assert frames
        if mode == 'lookup':
            assert frames[-1]['type'] != 'response.' + resource['status']
        else:
            assert frames[-1]['response'] == resource
        wire = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n' for e in frames)
        key = name + '/' + mode
        assert key not in cases
        cases[key] = dict(body=body, rid=resource['id'], saved=json.dumps(resource), wire=wire, mode=mode,
                          after=cut - 1 if cut else None, beta=mode == 'numeric', last=frames[-1]['sequence_number'],
                          old=resource['status'], new='rejected' if conflict else resource['status'])

    for tag, first in [('direct', 0), ('program', 1)]:
        original = BASE['parse'](raw[tag + '.wire'])
        assert original == BASE['parse'](raw[tag + '-replay.wire'])
        assert original[-1]['response'] == json.loads(raw[tag + '-stored.wire'])
        cuts = {'command': 4 + first*2, 'delta': 8 + first*2, 'row': 9 + first*2}
        for status in ('failed', 'incomplete', 'cancelled'):
            prefix = tag + '/' + status + '/'
            events = deepcopy(original)
            body = json.loads(raw[tag + '.json'])
            if status == 'cancelled':
                body['background'] = True
                for event in events:
                    if 'response' in event:
                        event['response']['background'] = True
            events[-1]['type'] = 'response.' + status
            resource = events[-1]['response']
            resource.update(status=status, completed_at=None,
                            error=dict(code='server_error', message='fixture') if status == 'failed' else None,
                            incomplete_details=dict(reason='max_output_tokens') if status == 'incomplete' else None)
            for part, index in cuts.items():
                for bad in (False, True):
                    label = prefix + part + ('-changed' if bad else '')
                    stream = deepcopy(events)
                    # Mutate only the seen fragment. Keep the terminal, the stored
                    # resource, and all complete item snapshots mutually identical.
                    if bad:
                        event = stream[index]
                        if part == 'command':
                            event['delta'] = 'conflicting command'
                        elif part == 'delta':
                            event['delta'] = dict(stdout='conflicting output')
                        else:
                            event['output'][0]['outcome']['exit_code'] = 9
                    add(label, body, stream[:index+1], 'lookup', resource, conflict=bad)
                    if status != 'cancelled':
                        add(label, body, stream, 'stream', resource, conflict=bad)
                        add(label, body, stream, 'numeric', resource, cut=index, conflict=bad)
            # ShellOutput stores only a finished command row. Uncommitted
            # stdout can have been observed without a corresponding stored row.
            partial = deepcopy(resource)
            partial['output'] = partial['output'][:first+2]
            result = partial['output'][-1]
            result.update(status='incomplete', output=[])
            for part in ('delta', 'row'):
                visible = events[:cuts[part]+1]
                add(prefix + 'open-' + part, body, visible, 'lookup', partial, conflict=part == 'row')
            # Native command events use only output_index and command_index.
            forged = deepcopy(events)
            forged[cuts['command']]['item_id'] = 'other'
            add(prefix + 'extra-id', body, forged[:cuts['command']+1], 'lookup', resource, conflict=True)
            if status != 'cancelled':
                add(prefix + 'extra-id', body, forged, 'stream', resource, conflict=True)
            # A later failure cannot turn a mismatched output into a live item.
            live = deepcopy(events)
            live[cuts['delta']-1]['item']['call_id'] = 'other'
            changed = live[-1]['response']
            for row in (live[cuts['row']+1]['item'], changed['output'][first+1]):
                row.update(call_id='other', status='in_progress')
            add(prefix + 'active', body, live[:cuts['row']+1], 'lookup',
                dict(changed, output=changed['output'][:first+2]), conflict=True)
            if status != 'cancelled':
                add(prefix + 'active', body, live, 'stream', changed, conflict=True)
                # The old reader already rejected these paths through the
                # container reference check or pending program command.
                if status == 'incomplete' or tag == 'program':
                    cases[prefix + 'active/stream']['old'] = 'rejected'
    # The native interpreter publishes its code before running the worker.
    with tarfile.open(INTERPRETER) as archive:
        def load(name):
            return archive.extractfile('primary/default-' + name).read().decode()

        source = json.loads(load('create.request.json'))
        interpreter = BASE['parse'](load('create.wire'))
        assert len(interpreter) == 18
        assert (interpreter[-1]['response']['output'] == json.loads(load('get-default.wire'))['output']
                == BASE['parse'](load('replay-default.wire'))[-1]['response']['output'])
        assert interpreter[4]['delta'] == interpreter[5]['code'] == interpreter[8]['item']['code']
    for status in ('failed', 'incomplete', 'cancelled'):
        body = dict(source)
        events = deepcopy(interpreter)
        if status == 'cancelled':
            body['background'] = True
            for event in events:
                if 'response' in event:
                    event['response']['background'] = True
        events[-1]['type'] = 'response.' + status
        resource = events[-1]['response']
        resource.update(status=status, completed_at=None,
                        error=dict(code='server_error', message='fixture') if status == 'failed' else None,
                        incomplete_details=dict(reason='max_output_tokens') if status == 'incomplete' else None)
        for field, index in [('delta', 4), ('code', 5)]:
            for bad in (False, True):
                label = 'interpreter/' + status + '/' + field + ('-changed' if bad else '')
                stream = deepcopy(events)
                if bad:
                    stream[index][field] = 'changed input'
                add(label, body, stream[:index+1], 'lookup', resource, conflict=bad)
                if status != 'cancelled':
                    add(label, body, stream, 'stream', resource, conflict=bad)
                    add(label, body, stream, 'numeric', resource, cut=index, conflict=bad)
        for state in ('in_progress', 'interpreting', 'incomplete'):
            result = dict(resource, output=[dict(resource['output'][0], outputs=None, status=state)])
            result.pop('output_text', None)
            add('interpreter/' + status + '/' + state, body, events[:6], 'lookup', result,
                conflict=state != 'incomplete')
        if status != 'cancelled':
            suffix = deepcopy(events)
            suffix[4]['delta'] = suffix[4]['delta'][1:]
            for label, stream, start, bad in (('full', events, 3, False), ('lost', suffix, 3, True),
                                             ('suffix', suffix, 4, False)):
                add('interpreter/' + status + '/' + label, body, stream, 'numeric', resource, cut=start, conflict=bad)
    prior = BASE['fixtures']()
    for path in ('get', 'stream', 'numeric-beta', 'lookup'):
        base = prior['missing-child/' + path]
        parent, call = base['body']['input']
        receipt = json.loads(prior['program-typed/get']['saved'])['output'][2]
        receipt.pop('max_output_length')
        assert len(receipt['output'][0]['stdout']) > 1
        normal = dict(call, action=dict(call['action'], max_output_length=128))
        small = dict(call, action=dict(call['action'], max_output_length=1))
        direct = dict(normal, caller=dict(type='direct'))
        direct_result = dict(receipt, caller=dict(type='direct'))
        local = dict(small, environment=dict(type='local'))
        missing = dict(small)
        del missing['environment']
        unscoped = dict(missing, caller=dict(type='direct'))
        ref = dict(type='item_reference', id='hidden')
        for name, history, bad in [
                ('inherit', [parent, normal, receipt], False),
                ('opaque', [ref, normal, receipt], False),
                ('local', [parent, local, receipt], False),
                ('env-missing', [parent, missing, receipt], True),
                ('env-null', [parent, dict(missing, environment=None), receipt], True),
                ('direct-missing', [unscoped, direct_result, parent], False),
                ('direct-null', [dict(unscoped, environment=None), direct_result, parent], False),
                ('direct', [direct, direct_result, parent], False),
                ('direct-over', [dict(direct, action=small['action']), direct_result, parent], True),
                ('reused', [parent, small, dict(small, id='again'), receipt], True),
                ('orphan', [parent, receipt], True),
                ('order', [normal, parent, receipt], True),
                ('second', [parent, normal, receipt, dict(call, id='s2', call_id='c2'),
                            dict(receipt, id='o2', call_id='c2')], False),
                ('over', [parent, small, receipt], True),
                ('repeat', [parent, normal, receipt, dict(receipt, id='o2',
                                                         caller=dict(type='program', caller_id='other'))], True)]:
            cases['history/' + name + '/' + path] = dict(
                base, body=dict(base['body'], input=history), new='rejected' if bad else 'answer')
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
            cmd = ([sdk[tag], '-IB', PRIOR / 'read.py', root] if tag.startswith('python-')
                   else ['node', PRIOR / 'read.mjs', root, sdk[tag]])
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
    assert len(cases) == 219 and sum(c['old'] != c['new'] for c in cases.values()) == 119
    assert sum(c['beta'] for c in cases.values()) == 53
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
                    reads = [True, False] if path == 'lookup' else [path != 'get']
                    if version == 'new' and key.startswith('history/') and state == 'rejected':
                        # The conflicting prior receipt fails on entry, before the first event.
                        reads, position = [path != 'get'], c['after']
                    if version == 'new' and key.endswith('/extra-id/lookup'):
                        reads = [True]  # Invalid command event, no need for a GET.
                    expected = [reads, state, terminal, c['last'] if terminal else position]
                    assert row == expected, (version, tag, mode, key, row, expected)
    print('2190 pairs, 1190 corrected, 1000 preserved, 530 beta, 960 old / 820 new same-ID lookups')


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
