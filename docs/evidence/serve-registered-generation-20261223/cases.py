"""Exercise inherited settings without changing the retained project record."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parent.parent / 'serve-verified-project-title-20261223'


def cases(*, extended=True):
    prior = runpy.run_path(str(BASE/'cases.py'))['cases']()
    rows = {}
    wrong = dict(model='other-model', temperature=0.5, top_p=0.7, instructions='another title',
                 max_output_tokens=385, truncation='auto', effort='high', mode='pro', context='current_turn',
                 summary='concise')
    extra = ('custom','effort-null','missing-default','null','object','explicit','empty','limit','legacy','typed','literal','bad-null','bad-default',
             'bad-empty','bad-limit','bad-option','bad-variable','bad-model','bad-effort','bad-name','bad-declared')
    for mode in ('get','key','ok'):
        for rule in ('valid',*wrong,*(extra if extended else ())):
            if mode=='ok' and rule in ('bad-model','bad-effort','bad-variable','bad-name','bad-declared'):
                continue
            row = deepcopy(prior[mode+'/title/inherit'])
            body = row['body']
            template = row['fv']['definition']
            settings = template['request']
            keys = ('model','temperature','max_output_tokens','reasoning','instructions')
            for name in keys:
                settings[name] = body.pop(name)
            settings['top_p'] = 1
            settings['truncation'] = 'disabled'
            settings['instructions'] = 'Title {{ value }}. {{value}}'
            settings['reasoning']['context'] = 'auto'
            if mode=='ok':
                events = [json.loads(chunk.split('data: ',1)[1]) for chunk in row['reply'].split('\r\n\r\n') if chunk]
                snapshots = [e['response'] for e in events if 'response' in e]
                initial = [e['response'] for e in row['prefix'] if 'response' in e]
            else:
                snapshots,initial = [row['reply']],[]
            all_rows = initial + snapshots
            for reply in all_rows:
                reply['instructions'] = 'Title 794. 794'
            if rule=='custom':
                settings.update(temperature=.75,top_p=.85,truncation='auto',reasoning=dict(effort='low',context='current_turn'))
                for r in all_rows:
                    r.update(temperature=.75,top_p=.85,truncation='auto')
                    r['reasoning'].update(effort='low',context='current_turn')
            if rule=='effort-null':
                settings['reasoning'] = dict(effort=None,context=None,summary=None)
                for r in all_rows:
                    r['reasoning']['effort'] = 'medium'
            if rule=='missing-default':
                del settings['temperature'],settings['instructions'],settings['reasoning']
                for r in all_rows:
                    r.update(temperature=1,instructions=None)
                    r['reasoning']['effort'] = 'medium'
            if rule in wrong:
                for reply in snapshots:
                    dest = reply['reasoning'] if rule in ('effort','mode','context','summary') else reply
                    dest[rule] = wrong[rule]
            if rule in ('null','bad-null'):
                for key in ('temperature','max_output_tokens','reasoning','instructions','truncation','top_p'):
                    body[key] = None
                for reply in all_rows:
                    reply.update(instructions=None,temperature=1,max_output_tokens=99)
                    reply['reasoning']['effort'] = 'medium'
                if rule=='bad-null':
                    snapshots[-1]['temperature'] = 0
            if rule in ('object','bad-option'):
                settings['reasoning'].update(mode='pro',summary='auto')
                body['reasoning'] = {'effort':'none'}
                if rule=='bad-option':
                    snapshots[-1]['reasoning']['mode'] = 'pro'
            if rule=='explicit':
                body.update(temperature=0,instructions='title {{value}}',model=settings['model'],max_output_tokens=384)
                settings.update(temperature=1,model='other-alias',max_output_tokens=64)
                for r in all_rows:
                    r['instructions'] = body['instructions']
            if rule in ('empty','bad-empty'):
                settings['instructions'] = ''
                for r in all_rows:
                    r['instructions'] = ''
                if rule=='bad-empty':
                    snapshots[-1]['instructions'] = None
            if rule in ('limit','bad-default'):
                del settings['max_output_tokens'], settings['top_p']
                if rule=='bad-default':
                    snapshots[-1]['top_p'] = 0.125
            if rule=='bad-limit':
                snapshots[-1]['max_output_tokens'] = None
            if rule=='legacy':
                settings['reasoning']['generate_summary'] = 'concise'
                for r in all_rows:
                    r['reasoning']['summary'] = 'concise'
            if rule in ('typed','literal','bad-variable','bad-declared'):
                value = {'type':'input_text','text':'{{value}}'} if rule=='typed' else '{{value}}'
                template['variables']['title'] = 'input_text' if rule in ('typed','bad-variable') else 'string'
                settings['instructions'] = '{{title}}'
                for ref in [body['prompt'],*(r['prompt'] for r in all_rows)]:
                    ref['variables']['title'] = deepcopy(value)
                for r in all_rows:
                    r['instructions'] = '{{value}}'
                if rule=='bad-declared':
                    del template['variables']['title']
            if rule=='bad-name':
                settings['instructions'] = '{{missing}}'
            if rule=='bad-model':
                settings['model'] = None
            if rule=='bad-effort':
                settings['reasoning']['effort'] = 'bad'
            if mode=='ok':
                row['reply'] = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e,ensure_ascii=False)+'\r\n\r\n' for e in events)
            row['outcome'] = 'invalid' if rule in wrong or rule.startswith('bad-') else 'ok'
            rows[mode+'/generation/'+rule] = row
    return rows
