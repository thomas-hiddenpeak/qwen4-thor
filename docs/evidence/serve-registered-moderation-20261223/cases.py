"""Keep the approval and document fixed while varying retained review decisions."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parent.parent / 'serve-verified-project-title-20261223'


def recorded(kind):
    wire = (BASE.parent/'serve-moderation-business-20261110'/(kind+'.wire')).read_bytes()
    if wire.startswith(b'{'):
        return json.loads(wire)
    snapshots = [json.loads(line[5:]) for line in wire.splitlines() if line.startswith(b'data: {')]
    return snapshots[-1]['response']


def cases(*, extended=True):
    old = runpy.run_path(str(BASE/'cases.py'))['cases']()
    inputs = {k: recorded(k) for k in ('score','tool','prewarm','input_block','output_block','score-failure')}
    rows = {}
    good = ('valid','score','explicit','disabled','override','failure-score','override-warm')
    fail = ('missing','failed-review','input-flag','output-flag','skip','parent-missing','warm-answer')
    more = ('no-usage','no-report','invalid-model','invalid-rule','invalid-mode','invalid-warm','invalid-ttl',
            'invalid-typed','bad-control','disabled-report','score-flag','null-policy','explicit-block',
            'override-output','unknown-direction','unknown-policy','unknown-cache','bad-request')
    for mode in ('get','key','ok'):
        for rule in good+fail+(more if extended else ()):
            if mode=='ok' and rule in ('parent-missing','invalid-model','invalid-rule','invalid-mode','invalid-warm','invalid-ttl',
                                      'invalid-typed','unknown-direction','unknown-policy','unknown-cache','bad-request'):
                continue
            s = deepcopy(old[mode+'/title/inherit'])
            settings = s['fv']['definition']['request']
            body = s['body']
            def options(mode):
                return dict(model=body['model'],policy=dict(input=dict(mode=mode),output=dict(mode=mode)))
            if mode=='ok':
                events = [json.loads(chunk.split('data: ',1)[1]) for chunk in s['reply'].split('\r\n\r\n') if chunk]
                reply = events[-1]['response']
            else:
                reply = s['reply']
            settings['moderation'] = options('block')
            if rule=='parent-missing':
                s['pv']['definition']['request']['moderation'] = options('score')
            proof = inputs['score']
            if rule in ('failed-review','failure-score','explicit','override','explicit-block','override-output'):
                proof = inputs['score-failure']
            if rule=='skip':
                proof = inputs['prewarm']
            if rule in ('score','failure-score','score-flag','explicit-block'):
                settings['moderation'] = options('score')
            if rule=='explicit':
                body['moderation'] = options('score')
            if rule=='explicit-block':
                body['moderation'] = options('block')
            if rule=='override':
                body['moderation'] = dict(model=body['model'])
            if rule=='override-output':
                body['moderation'] = dict(model=body['model'],policy={'input':{'mode':'block'}})
            if rule in ('disabled','disabled-report'):
                body['moderation'] = None
            if rule=='null-policy':
                settings['moderation']['policy'] = None
            if rule in ('warm-answer','override-warm'):
                settings['prompt_cache_options'] = dict(prewarm=True)
            if rule=='override-warm':
                body['prompt_cache_options'] = {}
            if rule not in ('disabled','missing'):
                if rule!='no-report':
                    reply['moderation'] = deepcopy(proof['moderation'])
                if rule!='no-usage':
                    reply['q4t_moderation_usage'] = deepcopy(proof['q4t_moderation_usage'])
            if rule in ('score-flag','input-flag'):
                reply['moderation']['input'] = inputs['input_block']['moderation']['input']
            if rule=='output-flag':
                reply['moderation']['output'] = inputs['output_block']['moderation']['output']
            if rule=='invalid-model':
                del settings['moderation']['model']
            if rule=='invalid-rule':
                settings['moderation']['policy']['output'] = {}
            if rule=='invalid-mode':
                settings['moderation']['policy']['output']['mode'] = 'ignore'
                body['moderation'] = None
            if rule=='invalid-warm':
                settings['prompt_cache_options'] = dict(prewarm=0)
            if rule=='invalid-ttl':
                settings['prompt_cache_options'] = dict(ttl='4m')
            if rule=='invalid-typed':
                body['prompt_cache_options'] = None
            if rule=='bad-control':
                reply['q4t_moderation_usage']['model_steps'] = 0
            if rule=='unknown-direction':
                settings['moderation']['policy']['both'] = None
            if rule=='unknown-policy':
                settings['moderation']['ignored'] = True
            if rule=='unknown-cache':
                settings['prompt_cache_options'] = dict(other=False)
            if rule=='bad-request':
                body['moderation'] = {'model': ''}
            if mode=='ok':
                s['reply'] = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e,ensure_ascii=False)+'\r\n\r\n' for e in events)
            s['outcome'] = 'ok' if rule in good+('score-flag','null-policy','override-output') else 'invalid'
            rows[mode+'/review/'+rule] = s
    return rows
