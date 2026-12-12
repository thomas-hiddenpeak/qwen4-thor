"""Check all public response and event objects from the four recorded capacities."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from capacity_actor import parse_stream, sha

RESPONSES = {'bad_temperature': 'ErrorResponse', 'bad_thread': 'ErrorResponse',
             'bad_top_p': 'ErrorResponse', 'foreign': 'ErrorResponse', 'assistant': 'AssistantObject',
             'check_assistant': 'AssistantObject', 'run': 'RunObject', 'cancel': 'RunObject',
             'message': 'MessageObject', 'step': 'RunStepObject', 'chat': 'CreateChatCompletionResponse',
             'messages': 'ListMessagesResponse'}
RESOURCES = {'thread': 'ThreadObject', 'thread.run': 'RunObject',
             'thread.message': 'MessageObject', 'thread.run.step': 'RunStepObject'}
DELTAS = {'thread.message': 'MessageDeltaObject', 'thread.run.step': 'RunStepDeltaObject'}


def objects(wire):
    assert set(wire) == set(RESPONSES) | {'stream'}
    for name, schema in RESPONSES.items():
        yield schema, json.loads(wire[name])
    for name, resource in parse_stream(wire['stream']):
        group, _, state = name.rpartition('.')
        yield (DELTAS if state == 'delta' else RESOURCES)[group], resource


def check(schema=None):
    previous = HERE.parent / 'serve-citations-provider-release-20261213/issued.json'
    official = json.loads(previous.read_bytes())['method_reference']['official']
    validators = {}
    if schema:
        from jsonschema import Draft202012Validator
        data = schema.read_bytes()
        assert sha(data) == official
        components = json.loads(data)['components']
        for name in set(RESPONSES.values()) | set(RESOURCES.values()) | set(DELTAS.values()):
            validators[name] = Draft202012Validator({'$ref': '#/components/schemas/'+name, 'components': components})
    source = HERE/'capacity.wire.tar.gz'
    samples = {}
    with tarfile.open(source) as archive:
        for role in ('primary', 'fallback'):
            for cap in ('primary', 'light'):
                key = role + '/' + cap
                raw = archive.extractfile(key+'/http.json.gz').read()
                wire = json.loads(gzip.decompress(raw))
                observed = list(objects(wire))
                if validators:
                    for name, obj in observed:
                        validators[name].validate(obj)
                    msg = json.loads(wire['message'])
                    run = json.loads(wire['run'])
                    assert not validators['MessageObject'].is_valid(dict(msg, incomplete_details={'reason': 'unknown'}))
                    assert not validators['RunObject'].is_valid(dict(run, status='unknown'))
                samples[key] = dict(objects=len(observed), schemas=dict(Counter(n for n, _ in observed)),
                                    wire_sha256=sha(raw))
    return dict(official_sha256=official, archive_sha256=sha(source.read_bytes()), samples=samples,
                objects=sum(v['objects'] for v in samples.values()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('schema', type=Path)
    args = parser.parse_args()
    print(json.dumps(check(args.schema), indent=2))
