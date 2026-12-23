"""Keep the actual submitted messages separate from the registered prefix."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'
POSITIVE = ('text', 'typed', 'literal', 'image', 'file', 'retained')
NEGATIVE = ('null-status', 'null-id', 'extra', 'unknown', 'phase', 'cache', 'image-two', 'image-none', 'bad-file')


def change(sample, registered, label):
    request = sample['source']['request']
    history = sample['before']['items']
    saved = history[3]
    original = saved['content'][0]
    submitted = dict(role='user', content=request['input'])
    if label == 'typed':
        submitted = dict(type='message', role='user', content=[original])
    elif label == 'literal':
        original['text'] += ' {{unbound}}'
        submitted['content'] = original['text']
    elif label == 'retained':
        submitted = deepcopy(saved)
    elif label in ('null-id','null-status'):
        submitted[label.split('-')[1]] = None
    elif label == 'unknown':
        saved['extra'] = submitted['extra'] = False
    elif label == 'phase':
        saved['phase'] = submitted['phase'] = 'final_answer'
    elif label in ('extra', 'cache'):
        original['extra' if label == 'extra' else 'prompt_cache_breakpoint'] = None
        submitted['content'] = [original]
    elif label.startswith('image'):
        pic = dict(type='input_image', detail='auto', image_url='https://example.org/project.png')
        if label == 'image-two':
            pic['file_id'] = 'file_original'
        if label == 'image-none':
            pic['image_url'] = None
        submitted['content'] = [original, pic]
        saved['content'].append(dict(pic, image_url=None))
    elif label in ('file','bad-file'):
        doc = dict(type='input_file', file_id='file_doc' if label=='file' else None)
        saved['content'].append(doc)
        submitted['content'] = [original, doc]
    else:
        assert label == 'text'
    for page in sample['pages']:
        for i,item in enumerate(page['data']):
            if item['id'] == saved['id']:
                page['data'][i] = deepcopy(saved)
    if registered:
        request['input'] = [submitted]
    else:
        # Post the same prefix directly. There is no template on this turn.
        del request['prompt'], sample['source']['resource']['prompt']
        sample['pv'] = None
        request['input'] = [*deepcopy(history[:3]), submitted]
        request['input'][2]['call_id'] = None  # Same independent stored result.


def cases():
    seed = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get','key','ok'):
        for variant in ('registered','direct'):
            for label in POSITIVE + NEGATIVE:
                if label in NEGATIVE and mode == 'ok':
                    continue
                sample = deepcopy(seed[mode+'/title/history'])
                change(sample, variant == 'registered', label)
                sample['outcome'] = 'ok' if label in POSITIVE else 'invalid'
                samples[f'{mode}/{variant}/{label}'] = sample
    return samples
