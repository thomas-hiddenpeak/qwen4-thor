"""Response-only media, direct parent verification and slot ownership."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PARTS = dict(image=dict(type='input_image',file_id='file_x'),
             file=dict(type='input_file',file_data='YQ==',file_url=None,filename=None),
             text=dict(type='input_text',text='x',prompt_cache_breakpoint=None),
             conflict=dict(type='input_image',file_id='file_x',image_url='https://example.org/x'),
             empty=dict(type='input_file',file_url=None),
             shape=dict(type='input_text',text='x',extra='x'))


def cases():
    rows = runpy.run_path(str(HERE/'targets.py'))['cases']()
    samples = {}
    for stage in ('ordinary','parent','later','body'):
        for name, part in PARTS.items():
            key = 'get/' + ('later/retained-and-template' if stage=='body' else stage+'/absent')
            s = deepcopy(rows[key])
            if stage=='body':
                row = s['body']['input'][-1]
                saved = s['proof']['stored_items'][0]
                s['source']['results'][saved['call_id']] = [deepcopy(part)]
            elif stage=='later':
                row = s['fv']['definition']['request']['input'][3]
                saved = s['promptItems'][0]
            else:
                if stage=='parent':
                    row = s['pv']['definition']['request']['input'][3]
                else:
                    row = s['source']['request']['input'][1]
                saved = s['source']['history']['referenced_items'][0]
                s['before']['items'][3]['output'] = [deepcopy(part)]
            assert row['id'] == saved['id']
            row['output'], saved['output'] = [deepcopy(part)], [deepcopy(part)]
            public, = [item for page in s['pages'] for item in page['data'] if item['id']==saved['id']]
            public['output'] = [deepcopy(part)]
            s['outcome'] = 'ok' if name in ('text','image','file') else 'invalid'
            samples['get/'+stage+'/'+name] = s
    return samples
