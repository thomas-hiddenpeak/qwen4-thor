"""Recheck the same physical video inputs with both original calls synchronous."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-split-tool-inputs-20261222'
SPLIT = runpy.run_path(str(PRIOR / 'cases.py'))


def cases():
    saved = SPLIT['cases']()
    media = runpy.run_path(str(SPLIT['BUILD']['VIDEO'] / 'cases.py'))['cases']()
    outcomes = {}

    def add(name, template='file', late=()):
        row = deepcopy(saved['video/' + template])
        source = row['source']
        # Modify only the invocations, original declarations and projections
        # carrying async flags. Never rewrite actual tool output strings.
        prefix = row['before']['items']
        received = [item for p in row['pages'] if p != 'disconnect' for item in p['data']]
        request = source['request']['input']
        for group in (request + source['resource']['output'], prefix, received):
            for item in group:
                if item['type'] == 'additional_tools':
                    for tool in item['tools']:
                        if tool['name'] not in late:
                            tool.pop('async', None)
                elif item['type'] in ('function_call', 'custom_tool_call') and item['name'] not in late:
                    item.pop('async', None)
        outcomes[name] = row
        return row

    normal = add('sync/file')
    native = SPLIT['split'](media['single-page'], [[0]])
    # Compare the reconstructed effective inputs with the original calls.
    assert normal == native
    for name in ('snapshot', 'null', 'omitted', 'selected', 'custom', 'reverse', 'two-appends',
                 'one-page', 'boundary', 'drop-0', 'drop-1', 'drop-2', 'empty', 'wrong-owner',
                 'duplicate-id', 'ambiguous', 'wrong-submission', 'wrong-receipt', 'wrong-order',
                 'same-twice', 'wrong-row-order', 'custom-view', 'other-id', 'late-wrong', 'fixed'):
        add('sync/' + name, name)
    add('mixed/async-first', late=('video',))
    add('mixed/sync-across-batches', 'two-appends', late=('version',))
    wrong = add('sync/no-last-proof', 'two-appends')
    del wrong['appends'][1]
    wrong.update(outcome='rejected', calls=0)
    # Keep receipt, request, page contents and budget internally consistent.
    # Only the unanswered second synchronous call now prevents continuation.
    missing = add('sync/missing', 'two-appends')
    outstanding = missing['appends'].pop()['receipt']['first_id']
    assert missing['before']['items'].pop()['id'] == outstanding
    saved_rows = [r for p in missing['pages'] for r in p['data'] if r['id'] != outstanding]
    missing.update(limit=100, budget=1, pages=[SPLIT['page'](saved_rows)], outcome='rejected', calls=0)
    ambiguous = add('sync/pending-twin', 'two-appends')
    posted = ambiguous['appends'][0]['submitted']['items'][0]
    del posted['call_id']
    posted['name'] = 'video'
    for obj in (ambiguous['appends'][0]['receipt']['data'][0], ambiguous['before']['items'][5],
                ambiguous['pages'][2]['data'][1]):
        obj['name'] = 'video'
    ambiguous.update(outcome='rejected', calls=0)
    return outcomes
