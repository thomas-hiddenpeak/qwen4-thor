"""Change only the supplied answer projection, response text or existing score control."""
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent/'serve-search-history-decimals-20261222'


def cases():
    fixtures = runpy.run_path(str(SOURCE/'cases.py'))
    for key, row in fixtures['cases']():
        seed, rule, origin, route, mode = key.split('/')
        if rule not in ('control','over-score') or origin == 'search':
            continue
        source = row['saved']
        data = json.loads(source)
        assert 'output_text' not in data
        text = ''.join(p['text'] for i in data['output'] if i['type'] == 'message'
                       for p in i['content'] if p['type'] == 'output_text')
        assert text and (fixtures['TOKENS']['over'] in source) == (rule == 'over-score')
        if rule == 'control':
            variants = [('absent', None), ('null', None), ('same', text), ('wrong', text+'!'),
                        ('number', 17), ('empty', ''), ('object', {'text':text})]
            if mode != 'stream':
                variants.extend([('parts', text+' 🔍 核对'), ('partial', text)])
        else:
            variants = [('score', text), ('both', text+'!')]
        for kind, projection in variants:
            raw = source
            if kind in ('parts', 'partial'):
                content = data['output'][-1]['content']
                extra = dict(type='output_text', text=' 🔍 核对', annotations=[], logprobs=[])
                assert source.count(fixtures['wire'](content)) == 1
                raw = raw.replace(fixtures['wire'](content), fixtures['wire']([*content,extra]))
            if kind != 'absent':
                raw = raw[:-1]+',"output_text":'+fixtures['wire'](projection)+'}'
            assert row['wire'].count(source) == int(mode in ('stream','numeric'))
            valid = kind in ('absent','null','same','parts')
            yield '/'.join((seed,kind,origin,route,mode)), dict(
                row, saved=raw, wire=row['wire'].replace(source,raw), valid=valid)
