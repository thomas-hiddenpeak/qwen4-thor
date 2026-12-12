"""Check the recorded Assistants responses against the pinned OpenAPI 3.1 document."""
import argparse
import gzip
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from capacity_actor import digest, events


def responses(wire):
    for label, schema in [('assistant', 'AssistantObject'), ('thread', 'ThreadObject'),
                          ('message', 'MessageObject'), ('passage', 'RunStepObject'),
                          ('index-0', 'VectorStoreFileObject')]:
        yield schema, json.loads(wire[label])
    objects = {'thread.run': 'RunObject', 'thread.message': 'MessageObject',
               'thread.run.step': 'RunStepObject'}
    deltas = {'thread.message': 'MessageDeltaObject', 'thread.run.step': 'RunStepDeltaObject'}
    for name, value in events(wire['stream']):
        category, _, state = name.rpartition('.')
        yield (deltas if state == 'delta' else objects)[category], value


def main(schema_path):
    from jsonschema import Draft202012Validator

    result = json.loads((HERE/'projection.json').read_bytes())
    schema = schema_path.read_bytes()
    assert digest(schema) == result['schema_sha256']
    source = HERE.parent/'capacity.wire.tar.gz'
    assert digest(source.read_bytes()) == result['wire_sha256']
    with tarfile.open(source) as archive:
        wire = json.loads(gzip.decompress(archive.extractfile(result['sample']).read()))
    components = json.loads(schema)['components']
    observed = list(responses(wire))
    assert len(observed) == result['cases'] and {n for n, _ in observed} == set(result['operations'])
    for name, body in observed:
        validator = Draft202012Validator({'$ref': '#/components/schemas/'+name, 'components': components})
        validator.validate(body)
    print(f'{len(observed)} original HTTP/SSE objects matched the pinned schema.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('schema', type=Path)
    main(parser.parse_args().schema)
