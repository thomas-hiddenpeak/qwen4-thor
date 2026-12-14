"""Use the native project query, its follow-up and an aliased two-tool response."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'serve-responses-call-limits-20261214'))
from limits import policy, policy_matrix


def matrix():
    source = policy_matrix()
    rows = {}
    for base in ('tls-nullable', 'mixed'):
        for mode in ('json', 'stream', 'suffix', 'lookup'):
            def add(name, valid):
                row = deepcopy(source[base])
                row.pop('wire', None)
                rows[f'{base}-{mode}-{name}'] = row
                row['valid'] = valid
                row['request'].update(model=row['resource']['model'], stream=True)
                if mode == 'json':
                    row['events'] = []
                elif mode == 'suffix':
                    row['start'] = row['events'][-2]['sequence_number']
                    row['events'] = row['events'][-1:]
                elif mode == 'lookup':
                    row['lookup'] = True
                    row['events'] = row['events'][:5]
                if mode in ('stream', 'suffix'):
                    row['events'][-1]['response'] = row['resource']
                return row

            add('original', True)
            add('wrong-model', False)['resource']['model'] = 'other'
            del add('no-model', False)['resource']['model']
            if mode == 'stream':
                add('early-model', False)['events'][1]['response']['model'] = 'other'
            if base == 'tls-nullable':
                add('parent', False)['resource']['previous_response_id'] = 'resp_unrelated'
                del add('orphan', False)['resource']['previous_response_id']
                add('extra-conversation', False)['resource']['conversation'] = {'id': 'conv_unrelated'}
            else:
                for tag, selector in [('id', 'conv_one'), ('object', {'id': 'conv_one'})]:
                    for state, valid in [('match', True), ('swap', False), ('missing', False)]:
                        row = add(tag+'-'+state, valid)
                        row['request']['conversation'] = selector
                        for event in row['events']:
                            if 'response' in event:
                                event['response']['conversation'] = {'id': 'conv_one'}
                        if state == 'missing':
                            row['resource'].pop('conversation', None)
                        else:
                            row['resource']['conversation'] = {'id': 'conv_one' if valid else 'conv_two'}
                row = add('unexpected-parent', False)
                row['request']['previous_response_id'] = None
                row['resource']['previous_response_id'] = 'resp_unrelated'
    for key in ('tls-call', 'tls-omitted'):
        for valid in (True, False):
            row = deepcopy(source[key])
            row.pop('wire', None)
            row.update(valid=valid)
            if not valid:
                row['resource']['model'] = 'other'
            rows[key + ('-valid' if valid else '-swap')] = row
    return rows


def run(directory, mode):
    with patch.object(policy, 'matrix', matrix):
        return policy.read(directory, mode)


def transport():
    with patch.object(policy, 'matrix', matrix):
        return policy.transport()


if __name__ == '__main__':
    if sys.argv[1] == 'sdk':
        result = policy.sdk.run(json.loads(Path(sys.argv[2]).read_bytes()), transport())
    else:
        result = run(Path(sys.argv[2]), sys.argv[1])
    print(json.dumps(result, indent=2))
