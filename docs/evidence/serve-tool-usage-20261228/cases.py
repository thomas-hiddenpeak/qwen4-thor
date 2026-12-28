"""Reuse actual SDK inputs, then change only accounting or its placement."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE.parent/'serve-turn-client-20261228/cases.py'))
VERSIONS = BASE['VERSIONS']
IMAGE = dict(input_tokens=0, input_tokens_details=dict(text_tokens=0, image_tokens=0),
             output_tokens=0, total_tokens=0)
ZERO = dict(image_gen=IMAGE, web_search=dict(num_requests=0))
SEARCH = dict(image_gen=IMAGE, web_search=dict(num_requests=1))
INVALID = dict(ZERO, web_search=dict(num_requests=-1))


def events(wire):
    return [json.loads(s[6:]) for s in wire.splitlines() if s.startswith('data: {')]


def inputs():
    for name, row in BASE['cases']().items():
        if '/actual/' in name:
            yield name, row
    # The two web captures do not declare hosted billing. Preserve the
    # search results and citations, including those in the offline SSE.
    web = HERE.parent/'serve-web-provider-20261128'
    for kind in ('responses', 'responses-offline'):
        body = json.loads((web/(kind+'.request.json')).read_bytes())
        wire = (web/(kind+'.wire')).read_bytes().decode()
        live = bool(body.get('stream'))
        frames = events(wire)
        reply = frames[-1]['response'] if live else json.loads(wire)
        for route in (['key', 'resume', 'replay'] if live else ['key', 'get']):
            yield 'web/'+kind+'/actual/'+route, dict(
                body=body, route=route, rid=reply['id'], calls=[], stream=live, multi=False, beta=False,
                get_include=body['include'], include=body['include'], after=None,
                answer=reply['output'][-1]['content'][0]['text'].strip(),
                last=frames[-1]['sequence_number'] if live else None,
                wire=wire if live else '', saved=json.dumps(reply) if live else wire)


def cases():
    result = {}
    for name, row in inputs():
        for label in ('actual', 'report', 'negative', 'bad_start', 'bad_cache', 'rounded', 'original_field'):
            if label == 'bad_start' and (not row['stream'] or row['after'] is not None):
                continue
            if label in ('rounded', 'bad_cache', 'original_field') and not name.startswith(('web/', 'function/')):
                continue
            new = dict(deepcopy(row), label=label, valid=label in ('actual', 'report'))
            if label == 'original_field':
                new['body']['tool_usage'] = ZERO
            elif label != 'actual':
                report = SEARCH if name.startswith('web/') else ZERO
                if label == 'negative':
                    report = INVALID
                elif label == 'bad_cache':
                    report = dict(report, image_gen=dict(IMAGE, cached_tokens_details=dict(
                        cached_text_tokens=0, cached_image_tokens=1)))
                elif label == 'rounded':
                    report = SEARCH
                elif label == 'report':
                    new['report'] = report
                if new['stream']:
                    frames = events(new['wire'])
                    frames[0 if label == 'bad_start' else -1]['response']['tool_usage'] = (
                        INVALID if label == 'bad_start' else report)
                    new['wire'] = BASE['wire'](frames)
                else:
                    new['saved'] = json.dumps(dict(json.loads(new['saved']), tool_usage=report))
                if label == 'rounded':
                    key = 'wire' if new['stream'] else 'saved'
                    target = '"num_requests": 1'
                    assert new[key].count(target) == 1
                    new[key] = new[key].replace(target, target+'.00000000000000001')
            result[name.replace('/actual/', '/'+label+'/')] = new
    bg = json.loads((HERE.parent/'serve-background-options-20261228/http.json').read_bytes())
    creation = bg['captured']['2h-create']
    usage = bg['captured']['2h-final']['usage']
    assert creation['first']['status'] == 'queued'
    for route in ('key', 'get'):
        for status in ('queued', 'in_progress'):
            for beta in (True, False):
                for label, change in (('base', {}), ('valid_usage', dict(usage=usage, tool_usage=ZERO)),
                                      ('bad_total', dict(usage=dict(usage, total_tokens=1))),
                                      ('negative', dict(tool_usage=INVALID)), ('null', dict(tool_usage=None))):
                    saved = dict(creation['first'], status=status, **change)
                    result[f'poll/{status}/{route}/{beta}/{label}'] = dict(
                        body=creation['body'], route=route, rid=saved['id'], pending=status,
                        stream=False, beta=beta, multi=False, calls=[], answer=None, label=label,
                        valid=label in ('base', 'valid_usage'), saved=json.dumps(saved), after=None, include=[])
    return result
