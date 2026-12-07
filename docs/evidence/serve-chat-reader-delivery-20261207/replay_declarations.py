"""Replay retained HTTP responses against the declarations in a sealed engine package."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import runpy

from jsonschema import Draft202012Validator


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('engine', type=Path)
    engine = parser.parse_args().engine
    manifest = json.loads((engine / 'manifest.json').read_bytes())

    def declaration(name):
        key = 'declarations/schemas/' + name + '.json'
        raw = (engine / key).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == manifest['files'][key]
        return json.loads(raw)

    spec = declaration('openapi')
    transport = declaration('response')
    application = declaration('application')
    base = '/v1/chat/completions'
    paths = spec['paths']
    final = paths[base]['post']['responses']['200']['content']
    stored = paths[base + '/{completion_id}']['get']['responses']['200']['content']
    schemas = {'completion': final['application/json']['schema'],
               'chunk': final['text/event-stream']['schema'],
               'stored_chat': stored['application/json']['schema']}
    validators = {}
    for name, schema in schemas.items():
        defs = (application if name == 'stored_chat' else transport)['$defs']
        validators[name] = (Draft202012Validator(dict(schema, components=spec['components'])),
                            Draft202012Validator({'$defs': defs, '$ref': '#/$defs/' + name}))

    evidence = Path(__file__).resolve().parents[1]
    fixture = runpy.run_path(str(evidence / 'serve-chat-wire-contract-20261207/replay.py'))
    cases = {case['name']: case for case in fixture['read_cases']()}
    counts = {}
    for label, case in cases.items():
        kind = 'stored_chat' if case['retrieve'] else 'chunk' if case['stream'] else 'completion'
        for value in case['frames']:
            for validator in validators[kind]:
                validator.validate(value)
        counts[label] = len(case['frames'])

    bad_function = copy.deepcopy(cases['function-json']['frames'][0])
    bad_function['choices'][0]['message']['tool_calls'][0]['function']['arguments'] = {}
    bad_custom = copy.deepcopy(cases['custom-json']['frames'][0])
    bad_custom['choices'][0]['message']['tool_calls'][0]['type'] = 'function'
    bad_citation = copy.deepcopy(cases['citation-json']['frames'][0])
    del bad_citation['choices'][0]['message']['annotations'][0]['url_citation']['title']
    bad_delta = next(copy.deepcopy(frame) for frame in cases['mixed-tool-sse']['frames']
                     if frame['choices'] and frame['choices'][0]['delta'].get('tool_calls'))
    del bad_delta['choices'][0]['delta']['tool_calls'][0]['index']
    bad_stored = copy.deepcopy(cases['stored-json']['frames'][0])
    bad_stored['choices'][0]['message']['content'] = {}
    rejected = {'function-arguments-object': ('completion', bad_function),
                'custom-kind-conflict': ('completion', bad_custom),
                'citation-missing-title': ('completion', bad_citation),
                'delta-missing-index': ('chunk', bad_delta),
                'stored-content-object': ('stored_chat', bad_stored)}
    for label, (kind, value) in rejected.items():
        for validator in validators[kind]:
            assert not validator.is_valid(value), label
    print(json.dumps({'cases': counts, 'objects': sum(counts.values()),
                      'rejected': list(rejected), 'validators_per_object': 2}))


if __name__ == '__main__':
    main()
