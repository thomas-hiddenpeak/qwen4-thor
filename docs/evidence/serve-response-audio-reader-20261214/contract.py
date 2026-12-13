"""Select JSON and streaming schemas through application, POST and GET."""
import json
from pathlib import Path
import sys

from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import cases, ROOT


def check():
    app = json.loads((ROOT / 'docs/serve-application-v1.schema.json').read_bytes())
    bundle = json.loads((ROOT / 'docs/serve-openapi-bundle-v1.json').read_bytes())
    rows = cases()
    validators = {}
    for name in ('response', 'response_event'):
        validators[name] = Draft202012Validator(
            {'$defs': app['$defs'], '$ref': '#/$defs/' + name})
    for route, method in (('/v1/responses', 'post'), ('/v1/responses/{response_id}', 'get')):
        content = bundle['paths'][route][method]['responses']['200']['content']
        for mime, key in [('application/json', 'response'), ('text/event-stream', 'response_event')]:
            validators[method + '_' + key] = Draft202012Validator(
                dict(content[mime]['schema'], components=bundle['components']))
    result = {}
    for name, validator in validators.items():
        event = name.endswith('event')
        normal = rows['full']['events'] if event else [
            rows[k]['resource'] for k in ('stored', 'nonstream', 'budget', 'cancelled')]
        for sample in normal:
            validator.validate(sample)
        rejected = []
        for key in ('bad-sample_rate_hz', 'bad-channels', 'bad-format', 'bad-data', 'empty',
                    'cancelled-with-audio'):
            value = rows[key]['resource']
            if event:
                value = dict(rows['full']['events'][-1], response=value)
            if not validator.is_valid(value):
                rejected.append(key)
        result[name] = dict(verified=len(normal), rejected=rejected)
    return result


if __name__ == '__main__':
    print(json.dumps(check(), indent=2))
