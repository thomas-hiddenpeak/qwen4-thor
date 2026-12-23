"""Retained messages in references, previous responses and conversation snapshots."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'
POSITIVE = ('text', 'image', 'file')
NEGATIVE = ('null', 'extra', 'role', 'phase', 'bad-file', 'image-two', 'status')


def change(sample, route, label):
    source = sample['source']
    request = source['request']
    items = sample['before']['items']
    saved = items[3]
    original = deepcopy(saved)
    inherited = route in ('previous_response_id','conversation')
    if route not in ('registered','template'):
        del request['prompt'], source['resource']['prompt']
        sample['pv'] = None
    if label in ('image','image-two','masked'):
        pic = dict(type='input_image', detail='auto', image_url='https://example.org/project.png')
        if label == 'image-two':
            pic['file_id'] = 'file_original'
        if label == 'masked':
            pic['image_url'] = None
        original['content'].append(pic)
    elif label in ('file','bad-file'):
        original['content'].append(dict(type='input_file', file_id='file_doc' if label=='file' else None))
    elif label == 'null':
        original['content'] = None
    elif label == 'role':
        del original['role']
    elif label == 'phase':
        original['phase'] = 'final_answer'
    elif label == 'extra':
        original['extra'] = None
    elif label == 'status':
        original['status'] = None
    else:
        assert label == 'text'
    # Replay a consistent public projection. Agreement with a later copy
    # cannot authenticate a damaged retained source.
    saved.clear()
    saved.update(deepcopy(original))
    if label == 'image' or label == 'image-two' and not inherited:
        saved['content'][-1]['image_url'] = None
    if not inherited and label == 'status':
        saved['status'] = 'completed'
    if inherited:
        name = 'resp_old' if route == 'previous_response_id' else 'conv_old'
        request[route] = name
        request['input'] = []
        source['resource'][route] = name if route == 'previous_response_id' else dict(id=name)
        source['history'] = dict(inherited={route:name,'items':deepcopy(items[:4])})
    else:
        source['history']['referenced_items'].append(original)
        request['input'] = [dict(id=saved['id'])]
        if route == 'template':
            sample['pv']['definition']['request']['input'].extend(request['input'])
            request['input'] = []
        if route == 'direct':
            request['input'][:0] = deepcopy(items[:3])
            request['input'][2]['call_id'] = None
    for page in sample['pages']:
        for i,item in enumerate(page['data']):
            if item['id'] == saved['id']:
                page['data'][i] = deepcopy(saved)


def cases(*, baseline=False):
    seed = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get','key','ok'):
        for route in ('registered','direct','previous_response_id','conversation','template'):
            labels = POSITIVE + NEGATIVE + (('masked',) if route in ('direct','registered','template') else ())
            for label in labels:
                # Separate controls for real references in the template itself.
                if route == 'template' and baseline:
                    continue
                # The prior Node reader raised a TypeError on null content
                # before delivering an SDK result. Keep the case in the final run.
                if baseline and label == 'null' and route in ('registered', 'direct'):
                    continue
                if label not in POSITIVE and mode == 'ok':
                    continue
                sample = deepcopy(seed[mode+'/title/history'])
                change(sample, route, label)
                sample['outcome'] = 'ok' if label in POSITIVE else 'invalid'
                samples[f'{mode}/{route}/{label}'] = sample
    return samples
