"""Exercise copied input-page numbers and hosted declarations on the two turns."""
from copy import deepcopy
from pathlib import Path
import runpy


def cases():
    rows = runpy.run_path(str(Path(__file__).resolve().with_name('references.py')))['cases']()
    result = {}
    for stage in ('parent','later'):
        for rule in ('declaration','search'):
            for label in ('mcp','file','inline','decimal'):
                s = deepcopy(rows['get/'+stage+'/'+rule])
                data = [row for page in s['pages'] for row in page['data']]
                before = s['before']['items']
                later = stage == 'later'
                proof = s['promptItems'] if later else s['source']['history']['referenced_items']
                pos = len(before) if later else 0
                index = pos+len(proof)
                for row in [proof[-1],data[index],*([before[index]] if not later else [])]:
                    if label == 'decimal':
                        if rule == 'declaration':
                            numeric = dict(deepcopy(data[1]['tools'][0]),name='score',
                                           output_schema=dict(type='number',minimum=0.25))
                            row['tools'].append(numeric)
                    elif label == 'file':
                        row['tools'].append(dict(type='file_search',vector_store_ids=['vs_original']))
                    else:
                        row['tools'].append(dict(type='mcp',server_label='office',
                                                 server_url='https://example.invalid/mcp'))
                if label == 'decimal':
                    if rule == 'search':
                        for row in [proof[0],data[pos+1],*([before[pos+1]] if not later else [])]:
                            row['arguments']['score'] = 0.25
                    s['fromPage'] = stage
                if label == 'inline':
                    items = s['fv' if later else 'pv']['definition']['request']['input']
                    items[1:1+len(proof)] = deepcopy(proof)
                    proof.clear()
                s['outcome'] = 'ok' if label=='decimal' else 'invalid'
                result['get/'+stage+'/'+rule+'-'+label] = s
    return result
