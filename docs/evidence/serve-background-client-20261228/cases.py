"""Retain the real tool streams and the three nonstreaming Thor generations."""
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
STREAMS = runpy.run_path(str(HERE.parent/'serve-stream-options-20261228/cases.py'))
VERSIONS = STREAMS['VERSIONS']


def cases():
    choices = dict(
        default={}, soonest=dict(completion_window='soonest', continuation_id='related/甲'),
        null=None, unknown=dict(extra='private'), invalid=dict(completion_window='24h'),
        null_hint=dict(continuation_id=None), long_stream=dict(completion_window='2h'))
    result = {}
    for name, row in STREAMS['cases']().items():
        if row['label'] != 'omitted':
            continue
        for key, value in choices.items():
            result[name.replace('/omitted/', '/'+key+'/')] = dict(
                row, label=key, valid=key in ('default', 'soonest'),
                body=dict(row['body'], background_options=value), multi=False, answer=None)

    record = json.loads((HERE.parent/'serve-background-options-20261228/http.json').read_bytes())
    for index, (window, answer) in enumerate([('2h', '42'), ('8h', '26'), ('soonest', '17')]):
        source = record['summary']['cases'][index]
        saved = record['captured'][window+'-final']
        assert saved['id'] == record['captured'][window+'-lookup']['id']
        assert source['request']['background_options']['completion_window'] == window
        assert saved['output'][0]['content'][0]['text'].strip() == answer
        for route in ('get', 'key'):
            for beta in (False, True):
                name = '/'.join(('thor', window, route, 'beta' if beta else 'ordinary'))
                result[name] = dict(body=source['request'], route=route, valid=True, beta=beta,
                    multi=source['multi'], label=window, include=[], rid=saved['id'],
                    saved=json.dumps(saved), after=None, last=None, calls=[], answer=answer)
    return result
