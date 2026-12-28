"""Re-use recorded tools and a structured answer. Change only the original controls."""
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
SOURCE = runpy.run_path(str(HERE.parent/'serve-response-operation-20261220'/'verify.py'))
VERSIONS = SOURCE['TAGS']
SELECTOR = 'message.input_image.image_url'
PADDING = 'include_obfuscation'


def cases():
    valid = dict(off=dict(stream_options={PADDING: False}), on=dict(stream_options={PADDING: True}),
                 empty=dict(stream_options={}), null=dict(stream_options=None), omitted={})
    invalid = dict(member_null=dict(stream_options={PADDING: None}), wrong_type=dict(stream_options={PADDING: 0}),
                   chat=dict(stream_options=dict(include_usage=False)), seed=dict(seed=1.25),
                   timeout=dict(request_timeout_ms=0), unpaired=dict(request_id='trace'))
    result = {}
    for family, request, wire, calls in SOURCE['samples'](SOURCE['BASE']['STOCK']['cases']()):
        frames = [json.loads(s[6:]) for s in wire.splitlines() if s.startswith('data: {')]
        assert request['stream'] is True and request['stream_options'] == {PADDING: False}
        assert frames[0]['type'] == 'response.created' and frames[1]['type'] == 'response.in_progress'
        saved = frames[-1]['response']
        original = {k: v for k, v in request.items() if k != 'stream_options'}
        for label, change in {**valid, **invalid}.items():
            body = dict(original, **change)
            for route in ('get', 'key', 'resume', 'replay', 'from_id'):
                start = 2 if route == 'resume' else 0
                after = 1 if route in ('resume','replay') else None
                include = [SELECTOR] if route in ('resume','replay') else []
                for beta in (False, True):
                    name = '/'.join((family, label, route, 'beta' if beta else 'ordinary'))
                    result[name] = dict(body=body, route=route, valid=label in valid, beta=beta,
                                        label=label, include=include, rid=saved['id'], saved=json.dumps(saved),
                                        after=after, last=len(frames)-1, calls=calls,
                                        wire=SOURCE['SAMPLES']['wire'](frames[start:], start))
    return result
