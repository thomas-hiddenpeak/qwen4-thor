"""Replay real program turns and perturb only the public request or wire."""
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
    with tarfile.open(HERE.parent / 'serve-programmatic-business-20261113/original.tar.gz') as archive:
        for name in ('function', 'custom', 'function-answer', 'custom-answer', 'local-program',
                     'ordinary-after-program', 'truncated', 'function-get', 'custom-get'):
            key = name.replace('-get', '-answer')
            request = json.load(archive.extractfile(key + '.request.json'))['request']
            wire = archive.extractfile(name + '.wire').read().decode()
            events = [json.loads(line[6:]) for line in wire.splitlines() if line.startswith('data: {')]
            resource = events[-1]['response'] if events else json.loads(wire)
            assert resource['status'] == ('incomplete' if name == 'truncated' else 'completed')
            rows[name] = dict(resource=resource, request=request, events=events, valid=True,
                              lookup=False, start=None, wire=wire)
    return rows


def matrix():
    rows = originals()

    def add(name, source='local-program', valid=False, mode='json'):
        row = rows[name] = deepcopy(rows[source])
        row.pop('wire', None)
        row['valid'] = valid
        events = row['events']
        if mode == 'json':
            row['events'] = []
        elif mode == 'suffix':
            row['start'] = events[2]['sequence_number']
            row['events'] = events[3:]
        elif mode == 'lookup':
            row['lookup'] = True
            row['events'] = events[:3]
            if source == 'custom-answer':
                # The stored GET omits unrequested logprobs, but keeps the program result.
                row['resource'] = deepcopy(rows['custom-get']['resource'])
        return row

    for key, fields in (('custom', ('code', 'fingerprint')), ('custom-answer', ('status', 'result'))):
        for mode in ('stream', 'lookup', 'suffix'):
            suffix = '-' + key + '-' + mode
            add('kept' + suffix, key, True, mode)
            for field in ('id', 'call_id', *fields):
                row = add(field + suffix, key, False, mode)
                item = row['events'][0 if mode == 'suffix' else 2]['item']
                item[field] = 'incomplete' if field == 'status' else item[field] + 'x'
        for position in (2, 3):
            for action in ('remove', 'duplicate'):
                events = add(f'{action}-{position}-{key}', key, mode='stream')['events']
                if action == 'remove':
                    events.pop(position)
                else:
                    events.insert(position, deepcopy(events[position]))
                for i, event in enumerate(events):
                    event['sequence_number'] = i
        for field in ('id', 'call_id', *fields):
            row = add('no-' + field + '-' + key, key)
            del row['resource']['output'][0][field]
        row = add('terminal-' + key, key, mode='stream')
        row['resource']['output'][0][fields[0]] += 'x'

    row = add('no-authorization')
    row['request'].update(tools=[], tool_choice='auto')
    add('no-selection')['request']['tool_choice'] = 'none'
    add('disabled')['request']['tools'][0]['enabled'] = False
    row = add('incomplete', valid=True)
    row['resource']['output'][1].update(status='incomplete', result='{"error":"program_call_budget_exhausted"}')
    add('unknown-status')['resource']['output'][1]['status'] = 'in_progress'
    add('orphan')['resource']['output'].pop(0)
    add('wrong-parent')['resource']['output'][1]['call_id'] = 'other'
    row = add('reverse')
    row['resource']['output'][:2] = reversed(row['resource']['output'][:2])
    for idx in (0, 1):
        output = add('duplicate-' + str(idx))['resource']['output']
        output.insert(idx+1, dict(output[idx], id='other'))
    row = add('duplicate-item')
    row['resource']['output'][1]['id'] = row['resource']['output'][0]['id']
    row = add('reused-as-child', 'function')
    row['resource']['output'][1]['call_id'] = row['resource']['output'][0]['call_id']
    row = add('reused-child-item', 'function')
    row['resource']['output'][1]['id'] = row['resource']['output'][0]['id']
    for kind in ('function', 'custom'):
        row = add('resume-' + kind, kind + '-answer', True)
        request = row['request']
        for name in ('previous_response_id', 'conversation'):
            request.pop(name, None)
        request['input'][:0] = deepcopy(rows[kind]['resource']['output'])
        row = add('resume-mismatch-' + kind, 'resume-' + kind)
        row['resource']['output'][0]['call_id'] = 'another'
        row = add('already-ended-' + kind, 'resume-' + kind)
        row['request']['input'].append(deepcopy(row['resource']['output'][0]))
        row = add('inherited-duplicate-' + kind, kind + '-answer')
        output = row['resource']['output']
        output.insert(1, dict(output[0], id='other'))
    return rows


def read(directory, mode):
    with patch.object(replay, 'matrix', matrix):
        return replay.read(directory, mode)


def transport():
    with patch.object(replay, 'matrix', matrix):
        return replay.transport()


if __name__ == '__main__':
    if sys.argv[1] == 'sdk':
        result = replay.sdk.run(json.loads(Path(sys.argv[2]).read_bytes()), transport())
    else:
        result = read(Path(sys.argv[2]), sys.argv[1])
    print(json.dumps(result, indent=2))
