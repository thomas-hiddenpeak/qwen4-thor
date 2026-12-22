"""Original service records with explicit, synthetic registry selections."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / 'serve-followup-resume-20261223'
RULES = ('control', 'parent', 'default', 'changed', 'inherited', 'explicit', 'null', 'conflict')


def samples():
    return runpy.run_path(str(PREVIOUS / 'cases.py'))['cases']()


def version(key, number='1', **settings):
    return dict(id=key, object='prompt.version', version=number,
                definition=dict(api='responses', variables={}, request=settings))


def simple(rows):
    for name in ('doc', 'video'):
        for cond in RULES:
            row = deepcopy(rows[name + '/get'])
            rid = 'pmpt_' + name
            ref = dict(id=rid)
            if cond == 'parent':
                row['source']['request']['prompt'] = ref
                row['source']['resource']['prompt'] = dict(ref, version='1')
            elif cond != 'control':
                row['body']['prompt'] = ref
                row['reply']['prompt'] = dict(ref, version='2' if cond in ('changed', 'conflict') else '1')
                if cond in ('inherited', 'explicit'):
                    row['reply']['top_logprobs'] = 2
                if cond == 'explicit':
                    row['body']['top_logprobs'] = 2
                if cond == 'null':
                    row['body'].update(top_logprobs=None, include=None)
                if cond == 'conflict':
                    row['body']['prompt']['version'] = '1'
            yield name + '/' + cond, row


def edit(row, label):
    # Keep the event numbers and all business outputs intact.
    new = dict(row['body']['prompt'], version='3')
    suffix = isinstance(row['reply'], str)
    if suffix:
        items = [json.loads(block.split('data: ', 1)[1]) for block in row['reply'].split('\r\n\r\n') if block]
        snapshots = [e['response'] for e in row.get('prefix', []) + items if 'response' in e]
    else:
        snapshots = [row['reply']]
    for snap in snapshots:
        snap.update(prompt=deepcopy(new), top_logprobs=0)
    last = snapshots[-1]
    if label == 'wrong-followup':
        last['prompt']['version'] = '4'
    elif label == 'wrong-score':
        last['top_logprobs'] = 2
    elif label == 'wrong-variable':
        last['prompt']['variables']['value'] = 'not the original'
    if suffix:
        row['reply'] = ''.join('event: ' + e['type'] + '\r\ndata: ' +
                               json.dumps(e, ensure_ascii=False) + '\r\n\r\n' for e in items)


def combined(row, label):
    src = row['source']
    variable = dict(type='input_text', text='Docs {{literal}}')
    pref = dict(id='pmpt_parent', variables={'topic':variable})
    src['request']['prompt'] = pref
    src['resource']['prompt'] = dict(pref, version='2')
    src['resource']['top_logprobs'] = 1
    src['resource']['model'] = row['body']['model']
    pv = version(pref['id'], '2', model=row['body']['model'], top_logprobs=1, input='Use {{ topic }}.')
    pv['definition']['variables'] = dict(topic='input_text')
    row['pv'] = pv
    if 'review' in src and label != 'missing-visible-scores':
        src['request']['top_logprobs'] = None
        src['resource']['top_logprobs'] = 0
    first = dict(type='message', role='user', id='item_registered_parent', status='completed',
                 content=[dict(type='input_text',text='Use '), variable, dict(type='input_text',text='.')])
    prior = len((src['history'] or {}).get('inherited', {}).get('items', []))
    row['before']['items'].insert(prior, first)

    row['body']['prompt'] = dict(id='pmpt_followup', variables=dict(value='794'))
    row['body'].update(top_logprobs=None, include=None)
    fv = version('pmpt_followup', '3', top_logprobs=2, include=['message.output_text.logprobs'],
                 input=[dict(role='developer', content=[dict(type='input_text', text='Release {{value}}')])])
    fv['definition']['variables'] = dict(value='string')
    row['fv'] = fv
    second = dict(type='message', role='developer', id='item_registered_followup', status='completed',
                  content=[dict(type='input_text',text='Release '),dict(type='input_text',text='794')])
    data = [r for page in row['pages'] for r in page['data']]
    data.insert(prior, deepcopy(first))
    slot = len(row['before']['items'])
    data.insert(slot, second)
    if label == 'explicit-version':
        row['body']['prompt']['version'] = '3'
        pref['version'] = '2'
    edit(row, label)
    if label == 'wrong-parent':
        src['resource']['prompt']['version'] = '4'
    elif label == 'parent-score':
        src['resource']['top_logprobs'] = 2
    elif label == 'parent-page':
        data[prior]['content'][1]['text'] = 'other'
    elif label == 'template-page':
        data[slot]['content'][1]['text'] = '795'
    elif label == 'approval':
        assert data[slot+1]['type'] == 'mcp_approval_response'
        data[slot+1]['approve'] = False
    elif label == 'result':
        data[-1]['output'] = '795'
    elif label == 'missing-version':
        del row['fv']
    elif label == 'swap':
        row['fv'], row['pv'] = pv, fv
    step = row['limit']
    row['pages'] = []
    for i in range(0, len(data), step):
        page = data[i:i+step]
        row['pages'].append(dict(object='list', data=page, first_id=page[0]['id'],
                                 last_id=page[-1]['id'], has_more=i+step < len(data)))
    row['budget'] = len(row['pages']) - int(label == 'budget')
    row['calls'] = 1 + len(row['pages'])
    if label in ('correct','explicit-version'):
        return
    row['outcome'] = 'invalid'
    if label in ('missing-visible-scores','wrong-parent','parent-score','missing-version','swap','budget'):
        row['calls'] = 0
    elif label.startswith('wrong-'):
        row['calls'] = 1
    elif label in ('parent-page','template-page','approval'):
        target = {'parent-page':prior, 'template-page':slot, 'approval':slot+1}[label]
        row['calls'] = 2 + target//step


def cases():
    rows = samples()
    cases = dict(simple(rows))
    for key, row in cases.items():
        name, cond = key.split('/')
        if cond == 'control':
            continue
        top = 2 if cond in ('null', 'inherited') else 0
        field = 'pv' if cond == 'parent' else 'fv'
        row[field] = version('pmpt_'+name, top_logprobs=top)
        if cond in ('changed','conflict'):
            row.update(outcome='invalid', calls=1)
    for name in ('doc', 'video'):
        for mode in ('get','key','ok'):
            labels = ['correct','explicit-version','wrong-followup','wrong-score','wrong-variable',
                      'parent-page','template-page','result']
            if name == 'doc':
                labels.append('approval')
            if mode == 'get':
                if name == 'doc':
                    labels.append('missing-visible-scores')
                labels.extend(['missing-version','swap','wrong-parent','parent-score','budget'])
            for label in labels:
                row = deepcopy(rows[name+'/'+mode])
                combined(row, label)
                cases[name+'/'+mode+'/'+label] = row
    return cases
