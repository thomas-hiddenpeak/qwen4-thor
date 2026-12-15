"""Mutate only call metadata in the historical function/custom and project fixtures."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / 'serve-tool-history-handoff-20261216'
spec = importlib.util.spec_from_file_location('history', BASE / 'scenarios.py')
history = importlib.util.module_from_spec(spec)
spec.loader.exec_module(history)

VALID = {'boundary', 'omitted', 'nullable-caller', 'project'}


def clients(source):
    previous = history.clients(source)
    rows = {}
    for family in ('function', 'custom', 'program'):
        program = family == 'program'
        row = previous[family + '/ok/' + ('recover' if program else 'stream')]
        events = [json.loads(line[6:]) for line in row['stream'].splitlines() if line.startswith('data: ')]
        result = json.loads(row['saved'])
        caller = result['output'][-1].get('caller', {'type': 'direct'})
        patches = {
            'long-id': {'id': '项' * 85 + 'ab'},
            'null-status': {'status': None},
            'extra-caller': {'caller': dict(caller, additional='x')},
        }
        if program:
            patches['project'] = {}
        else:
            patches.update({
                'boundary': {'id': '项' * 85 + 'a', 'caller': caller},
                'nullable-caller': {'caller': None},
                'omitted': {'caller': caller},
                'direct-parent': {'caller': dict(caller, caller_id=None)},
            })
        for label, patch in patches.items():
            resource = deepcopy(result)
            call = resource['output'][-1]
            call.update(patch)
            if label == 'omitted':
                del call['status']
            stream = deepcopy(events)
            if not program:
                stream[1]['item'].update(patch)
                stream[2]['item_id'] = stream[3]['item_id'] = call['id']
                stream[4]['item'] = call
                stream[5]['response'] = resource
                rows[family + '/' + label + '/stream'] = history.fixture(row['request'], resource, stream)
            rows[family + '/' + label + '/recover'] = history.fixture(row['request'], resource, stream[:1])
    return rows
