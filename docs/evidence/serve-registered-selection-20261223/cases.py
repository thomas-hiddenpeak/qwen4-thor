"""Vary retained cache, compaction and selection settings with one approved title lookup."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parent.parent / 'serve-verified-project-title-20261223'


def selection(name):
    wire = (BASE.parent/'serve-access-program-business-20261110'/(name+'.wire')).read_bytes()
    if wire.startswith(b'{'):
        result = json.loads(wire)
    else:
        result = [event['response'] for r in wire.splitlines()
                  if r.startswith(b'data: {') and 'response' in (event := json.loads(r[5:]))][-1]
    return {k:result[k] for k in ('access_programs','q4t_access_program')}


def cases(*, extended=True):
    old = runpy.run_path(str(BASE/'cases.py'))['cases']()
    rows = {}
    selected = {k:selection(k) for k in ('standard','explicit','implicit','fallback')}
    ok = ('default','cache','legacy','override','standard','explicit','implicit','fallback','compaction')
    conflict = ('key','retention','access','access-implicit','missing-provenance','parent-key','parent-access')
    preflight = ('parent-key','parent-access','context-threshold','context-count','context-type','invalid-access',
                 'null-access','unknown-access','invalid-key','invalid-retention','invalid-override')
    extra = ('empty-key','key-limit','empty-access','override-access','override-context','null-threshold',
             'injected-key','missing-key','missing-retention','missing-access','treatment','unknown-authority',
             'invalid-provenance','standard-changed','explicit-changed','switch-default','shift-policy',*preflight[2:])
    for mode in ('get','key','ok'):
        for rule in ok+conflict+(extra if extended else ()):
            if mode=='ok' and rule in preflight:
                continue
            if rule in ('switch-default','shift-policy') and mode!='ok':
                continue
            s = deepcopy(old[mode+'/title/inherit'])
            settings = s['fv']['definition']['request']
            parent = s['pv']['definition']['request']
            body = s['body']
            if mode=='ok':
                events = [json.loads(chunk.split('data: ',1)[1]) for chunk in s['reply'].split('\r\n\r\n') if chunk]
                snapshots = [e['response'] for e in s['prefix']+events if 'response' in e]
                reply = snapshots[-1]
            else:
                reply = s['reply']
                snapshots = [reply]
            key = 'records:read'
            if rule in ('cache','key','retention','override','legacy','missing-key','empty-key','key-limit'):
                settings.update(prompt_cache_key=key,prompt_cache_retention='24h')
                if rule=='empty-key':
                    settings['prompt_cache_key'] = ''
                if rule=='key-limit':
                    settings['prompt_cache_key'] = '文🗂'*256
                if rule=='legacy':
                    settings['prompt_cache_retention'] = 'in_memory'
                if rule=='override':
                    body.update(prompt_cache_key=None,prompt_cache_retention=None)
                else:
                    for r in snapshots:
                        r.update(prompt_cache_key=settings['prompt_cache_key'],
                                 prompt_cache_retention='in-memory' if rule=='legacy' else '24h')
            if rule=='key':
                reply['prompt_cache_key'] += '0'
            if rule=='injected-key':
                reply['prompt_cache_key'] = key
            if rule=='retention':
                reply['prompt_cache_retention'] = 'in_memory'
            if rule=='missing-key':
                del reply['prompt_cache_key']
            if rule=='missing-retention':
                del reply['prompt_cache_retention']
            if rule=='parent-key':
                parent['prompt_cache_key'] = key
            if rule=='parent-access':
                parent['access_programs'] = dict(cyber='standard')
            if rule in ('explicit','standard','implicit','fallback','access','access-implicit','empty-access',
                        'override-access','standard-changed','explicit-changed','missing-provenance','treatment',
                        'unknown-authority','invalid-provenance'):
                name = rule if rule in selected else 'standard' if rule in ('access','standard-changed') else 'explicit'
                if rule=='empty-access':
                    settings['access_programs'] = {}
                elif rule not in ('implicit','fallback'):
                    settings['access_programs'] = deepcopy(selected[name]['access_programs'])
                if rule=='override-access':
                    body['access_programs'] = {}
                for r in snapshots:
                    r.update(deepcopy(selected[name]))
                if rule=='access':
                    reply.update(deepcopy(selected['explicit']))
                if rule=='access-implicit':
                    reply.update(deepcopy(selected['fallback']))
                if rule=='missing-provenance':
                    del reply['q4t_access_program']
                if rule=='standard-changed':
                    reply['access_programs'] = None
                if rule=='explicit-changed':
                    reply['access_programs']['cyber'] = 'daybreak_red'
                if rule=='treatment':
                    reply['q4t_access_program']['treatment'] = 'standard'
                if rule=='unknown-authority':
                    reply['q4t_access_program']['authority'] = 'other'
                if rule=='invalid-provenance':
                    reply['q4t_access_program']['policy_sha256'] = '000'
            if rule in ('switch-default','shift-policy'):
                for r in snapshots:
                    r.update(deepcopy(selected['implicit']))
                if rule=='switch-default':
                    reply.update(deepcopy(selected['fallback']))
                else:
                    reply['q4t_access_program']['policy_sha256'] = 'a'*64
            if rule=='missing-access':
                del reply['access_programs']
            if rule in ('compaction','override-context','null-threshold','context-threshold','context-count','context-type'):
                settings['context_management'] = [dict(type='compaction',compact_threshold=128)]
                if rule=='override-context':
                    body['context_management'] = None
                if rule=='null-threshold':
                    settings['context_management'][0]['compact_threshold'] = None
                if rule=='context-threshold':
                    settings['context_management'][0]['compact_threshold'] = 0
                if rule=='context-count':
                    settings['context_management'] *= 2
                if rule=='context-type':
                    settings['context_management'][0]['type'] = 'other'
            if rule=='invalid-access':
                settings['access_programs'] = dict(cyber='unknown')
            if rule=='null-access':
                body['access_programs'] = None
            if rule=='unknown-access':
                settings['access_programs'] = dict(other='standard')
            if rule=='invalid-key':
                settings['prompt_cache_key'] = '文'*513
                body['prompt_cache_key'] = None
            if rule=='invalid-retention':
                settings['prompt_cache_retention'] = '2h'
            if rule=='invalid-override':
                body['context_management'] = [dict(type='compaction',compact_threshold=True)]
            if mode=='ok':
                s['reply'] = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e,ensure_ascii=False)+'\r\n\r\n' for e in events)
            s['outcome'] = 'ok' if rule in ok+extra[:6] else 'invalid'
            rows[mode+'/settings/'+rule] = s
    return rows
