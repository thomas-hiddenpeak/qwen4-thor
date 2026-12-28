"""Vary one effective limit on a retained tool call or project answer."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
OLD = runpy.run_path(str(HERE.parent/'serve-tool-usage-20261228/cases.py'))
VERSIONS = OLD['VERSIONS']
LIMIT = 'max_output_tokens'


def cases():
    result = {}
    for source, original in OLD['inputs']():
        if not (original['stream'] and original['route'] == 'key' and
                source.split('/')[0] in ('function', 'custom', 'query', 'thor')):
            continue
        frames = OLD['events'](original['wire'])
        assert [e['type'] for e in frames[:2]] == ['response.created', 'response.in_progress']
        selected = original['body'][LIMIT]
        assert all(e['response'][LIMIT] == selected for e in frames if 'response' in e)
        for mode in ('explicit', 'omitted', 'null'):
            for route in ('key', 'resume', 'replay'):
                mutations = ['ok']
                if mode != 'explicit':
                    mutations += ['end', 'remove', 'empty']
                    if route != 'resume':
                        mutations += ['progress', 'sparse']
                    if route == 'replay':
                        mutations.append('rewrite_all')
                for mutation in mutations:
                    row = deepcopy(original)
                    if mode == 'omitted':
                        del row['body'][LIMIT]
                    if mode == 'null':
                        row['body'][LIMIT] = None
                    chain = deepcopy(frames)
                    prefix = [] if route == 'key' else frames[:2]
                    if route == 'resume':
                        chain = chain[2:]
                    if mutation == 'rewrite_all':
                        for item in chain:
                            if 'response' in item:
                                item['response'][LIMIT] = selected + 1
                    elif mutation == 'end':
                        chain[-1]['response'][LIMIT] = selected + 1
                    elif mutation == 'remove':
                        del chain[-1]['response'][LIMIT]
                    elif mutation == 'empty':
                        chain[-1]['response'][LIMIT] = None
                    elif mutation == 'progress':
                        chain[1]['response'][LIMIT] = selected + 1
                    elif mutation == 'sparse':
                        del chain[1]['response'][LIMIT]
                    row.update(route=route, label=mutation, valid=mutation in ('ok', 'sparse'),
                               prefix=prefix, after=1 if prefix else None,
                               wire=OLD['BASE']['wire'](chain), last=chain[-1]['sequence_number'])
                    result['/'.join([source, mode, route, mutation])] = row
    return result
