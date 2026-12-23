"""Only persisted rows belong on a follow-up input page."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'


def change(sample, route, label):
    src = sample['source']
    request = src['request']
    history = src['history']
    before = sample['before']['items']
    data = [row for page in sample['pages'] for row in page['data']]
    secret = dict(type='message',id='private',role='user',status='completed',
                  content=[dict(type='input_text',text='earlier request')])
    seal = dict(type='compaction',id='compact',encrypted_content='q4tc1:compact:q4t1:opaque')
    if 'reasoning' in route:
        seal = dict(type='reasoning',id='reasoning',summary=[],encrypted_content='q4t1:reasoning')
    prefix = sample['pv']['definition']['request']['input']
    prefix.insert(0,deepcopy(seal))
    if not route.startswith('template'):
        del request['prompt'],src['resource']['prompt']
        sample['pv'] = None
        # This route submits the already rendered input, without a template.
        prefix[1] = dict(role='user', content=deepcopy(before[0]['content']))
        request['input'] = [*prefix,dict(role='user',content=request['input'])]
    history['sealed_prefix'] = dict(encrypted_content=seal['encrypted_content'],items=[secret])
    saved = dict(seal,encrypted_content=None) if seal['type']=='reasoning' else dict(seal)
    public = [saved]
    if route=='inherited-reasoning':
        prior = dict(secret,id='prior')
        public.insert(0,prior)
        request['previous_response_id'] = src['resource']['previous_response_id'] = 'resp_previous'
        history['inherited'] = dict(previous_response_id='resp_previous',items=[deepcopy(prior)])
    if label=='injected':
        public.insert(0,deepcopy(secret))
    if label=='wrong-seal':
        history['sealed_prefix']['encrypted_content'] = 'q4t1:other'
    if label=='wrong-id':
        saved['id'] = 'other'
    if label=='dropped':
        public.remove(saved)
    before[:0] = deepcopy(public)
    data[:0] = deepcopy(public)
    if route=='second-seal':
        request['include'] = ['reasoning.encrypted_content']
        output = src['resource']['output']
        index = len(before)-len(output)+1
        note = dict(type='reasoning',id='note',summary=[dict(type='summary_text',text='Check release')],
                    status='completed',encrypted_content='q4t1:second')
        output.insert(1,note)
        before.insert(index,dict(note,encrypted_content=None))
        data.insert(index,dict(note,encrypted_content=None))
    if label=='page':
        data[0]['id'] = 'changed'
    if label=='implicit':
        del sample['body']['input'][-1]['call_id']
    step = sample['limit']
    sample['pages'] = []
    for i in range(0,len(data),step):
        page = data[i:i+step]
        sample['pages'].append(dict(object='list',data=page,first_id=page[0]['id'],
                                    last_id=page[-1]['id'],has_more=i+step<len(data)))
    sample['budget'] = len(sample['pages'])
    sample['calls'] = 1+sample['budget']


def cases(*, baseline=False):
    seed = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get','key','ok'):
        if mode=='ok' and baseline:
            continue
        for route in ('compaction','reasoning','inherited-reasoning','template-compaction','template-reasoning','second-seal'):
            if route=='second-seal' and baseline:
                continue
            for label in ('valid','implicit','injected','wrong-seal','wrong-id','dropped','page'):
                if (mode=='ok' or route=='second-seal') and label not in ('valid','implicit','page'):
                    continue
                sample = deepcopy(seed[mode+'/title/history'])
                change(sample,route,label)
                if not baseline:
                    private = deepcopy(sample['before'])
                    for row in private['items']:
                        if row.get('id')=='reasoning':
                            row['encrypted_content'] = 'q4t1:reasoning'
                    sample['private'] = private
                sample['outcome'] = 'ok' if label in ('valid','implicit') else 'invalid'
                samples[f'{mode}/{route}/{label}'] = sample
    return samples
