"""Exercise the public schemas against real and modified response bodies."""
import json
from pathlib import Path
import sys

from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import cases, ROOT


def validate(directory):
    app = json.loads((directory / 'serve-application-v1.schema.json').read_bytes())
    bundle = json.loads((directory / 'serve-openapi-bundle-v1.json').read_bytes())
    validators = {}
    for kind in ('response', 'response_event'):
        validators[kind] = Draft202012Validator(
            {'$defs': app['$defs'], '$ref': '#/$defs/' + kind})
    for route, method in (('/v1/responses', 'post'), ('/v1/responses/{response_id}', 'get')):
        content = bundle['paths'][route][method]['responses']['200']['content']
        for content_type, key in (('application/json', 'response'), ('text/event-stream', 'response_event')):
            validators[method + '_' + key] = Draft202012Validator(
                dict(content[content_type]['schema'], components=bundle['components']))
    rows = cases()
    results = {}
    for key, validator in validators.items():
        accepted = {}
        for name, case in rows.items():
            if key.endswith('_event'):
                if not case['events']:
                    continue
                value = case['events'][-1]
            else:
                value = case['resource']
            accepted[name] = validator.is_valid(value)
            if case['valid'] and not accepted[name]:
                error = next(validator.iter_errors(value))
                raise AssertionError((key, name, error.json_path, error.message[:190]))
        results[key] = [name for name, ok in accepted.items() if not ok]
    return results


if __name__ == '__main__':
    print(json.dumps(validate(Path(sys.argv[1]) if sys.argv[1:] else ROOT / 'docs'), indent=2))
