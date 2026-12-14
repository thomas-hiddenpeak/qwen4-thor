"""Replay Thor search and project lookup exchanges without contacting a service."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tarfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'serve-response-tool-policy-20261214'))
import replay


def originals():
    rows = {}
    with tarfile.open(HERE.parent / 'serve-tool-discovery-business-20261113/business.tar.gz') as archive:
        for name in ('server-function', 'server-custom', 'server-function-answer', 'server-custom-answer',
                     'client-search', 'client-loaded', 'client-function-answer', 'additional-tools',
                     'additional-function-answer'):
            key = 'business-02/' + name
            request = json.load(archive.extractfile(key + '.request.json'))['request']
            wire = archive.extractfile(key + '.wire').read().decode()
            events = [json.loads(line[6:]) for line in wire.splitlines() if line.startswith('data: {')]
            resource = events[-1]['response'] if events else json.loads(wire)
            assert resource['status'] == 'completed' and bool(events) == bool(request.get('stream'))
            rows[name] = dict(resource=resource, request=request, events=events, valid=True,
                              lookup=False, start=None, wire=wire)
    return rows


def matrix():
    rows = originals()
    def add(name, source='server-function', valid=False, mode='json'):
        row = rows[name] = deepcopy(rows[source])
        row.pop('wire', None)
        row['valid'] = valid
        events = row['events']
        if mode == 'json':
            row['events'] = []
        elif mode == 'suffix':
            row['start'] = events[-2]['sequence_number']
            row['events'] = events[-1:]
        elif mode == 'lookup':
            row['lookup'] = True
            row['events'] = events[:next(i for i, e in enumerate(events)
                if e.get('item', {}).get('type') == 'tool_search_output') + 1]
        return row

    def child(tools):
        return next(t for t in tools if t['type'] == 'namespace')['tools'][0]

    for kind in ('function', 'custom'):
        source = 'server-' + kind
        for mode in ('json', 'suffix', 'stream', 'lookup') if kind == 'custom' else ('json',):
            suffix = '-' + kind + '-' + mode
            add('keep' + suffix, source, True, mode)
            row = add('invented' + suffix, source, False, mode)
            child(row['request']['tools'])['name'] = 'different'
            row = add('undeferred' + suffix, source, False, mode)
            child(row['request']['tools'])['defer_loading'] = False
            row = add('caller' + suffix, source, False, mode)
            child(row['resource']['output'][1]['tools'])['allowed_callers'] = ['programmatic']
            row = add('async' + suffix, source, False, mode)
            child(row['resource']['output'][1]['tools'])['async'] = True
            row = add('wrong-path' + suffix, source, False, mode)
            row['resource']['output'][0]['arguments']['paths'] = ['unrelated']
        row = add('qualified-' + kind, source, True)
        output = row['resource']['output']
        output[0]['arguments']['paths'] = ['project.' + output[2]['name']]
        row = add('before-activation-' + kind, source)
        row['request'].pop('conversation', None)
        output = row['resource']['output']
        output.insert(1, output.pop())
        row = add('no-load-' + kind, source)
        row['request'].pop('conversation', None)
        del row['resource']['output'][:2]
        row = add('orphan-' + kind, source)
        row['resource']['output'].pop(0)
        row = add('unanswered-' + kind, source)
        row['resource']['output'].pop(1)
        row = add('wrong-executor-' + kind, source)
        row['request']['tools'][0]['execution'] = 'client'
    for event_type in ('added', 'done'):
        for item_type in ('tool_search_call', 'tool_search_output'):
            row = add(event_type + '-' + item_type, 'server-custom', mode='stream')
            item = next(e['item'] for e in row['events'] if e['type'] == 'response.output_item.' + event_type
                        and e['item']['type'] == item_type)
            item['id'] += '-other'
    row = add('lookup-mismatch', 'server-custom', mode='lookup')
    child(row['events'][-1]['item']['tools'])['name'] = 'other'
    row = add('repeated-result')
    output = row['resource']['output']
    output.insert(2, dict(output[1], id='tso_repeat'))
    row = add('extra-result')
    row['resource']['output'][1]['tools'].append(dict(type='custom', name='unsolicited'))
    row = add('omitted-member')
    row['resource']['output'][1]['tools'].clear()
    row = add('server-call-id')
    row['resource']['output'][0]['call_id'] = 'unexpected'
    row = add('client-without-id', 'client-search')
    row['resource']['output'][0]['call_id'] = None
    row = add('client-no-choice', 'client-search')
    row['request']['tool_choice'] = 'none'
    row = add('client-declares-server', 'client-search')
    row['request']['tools'][0].pop('execution')
    row = add('client-double', 'client-search')
    output = row['resource']['output']
    output.append(dict(output[0], id='ts_other'))
    for source in ('client-loaded', 'additional-tools'):
        for override in ({'async': True}, {'allowed_callers': ['programmatic']}, {'type': 'custom'}):
            row = add(source + '-' + next(iter(override)), source)
            child(row['request']['input'][0]['tools']).update(override)
    row = add('missing-addition', 'additional-tools')
    row['request']['input'].pop(0)
    row['request'].pop('tools')
    row['request'].pop('tool_choice')
    row = add('unmatched-client', 'client-loaded')
    row['request'].pop('previous_response_id')
    row['request']['input'].insert(0, dict(rows['client-search']['resource']['output'][0], call_id='wrong'))
    row = add('matched-client', 'client-loaded', True)
    row['request'].pop('previous_response_id')
    row['request']['input'].insert(0, rows['client-search']['resource']['output'][0].copy())
    row = add('ignored-incomplete', 'matched-client')
    row['request']['input'][1]['status'] = 'incomplete'
    row = add('denied-by-replacement', 'additional-tools')
    extra = deepcopy(row['request']['input'][0])
    child(extra['tools'])['allowed_callers'] = ['programmatic']
    row['request']['input'].insert(1, extra)
    row = add('last-replacement', 'denied-by-replacement', True)
    row['request']['input'][:2] = reversed(row['request']['input'][:2])
    return rows


def read(directory, mode):
    rows = matrix()
    if mode != 'after':
        with patch.object(replay, 'matrix', lambda: rows):
            return replay.read(directory, mode)
    # The earlier replay harness expects every empty iterator to trigger
    # retrieval. A mismatched input must fail before even opening the iterator.
    early = {'unmatched-client': rows.pop('unmatched-client')}
    with patch.object(replay, 'matrix', lambda: early):
        rejected = replay.read(directory, 'before')
        assert rejected == {'unmatched-client': False}
    with patch.object(replay, 'matrix', lambda: rows):
        return {**replay.read(directory, mode), **rejected}


def transport():
    with patch.object(replay, 'matrix', matrix):
        return replay.transport()


if __name__ == '__main__':
    if sys.argv[1] == 'sdk':
        result = replay.sdk.run(json.loads(Path(sys.argv[2]).read_bytes()), transport())
    else:
        result = read(Path(sys.argv[2]), sys.argv[1])
    print(json.dumps(result, indent=2))
