"""Compare pinned schema paths and error positions with already-recorded CPU planning."""
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(HERE)]
from relations import cases, schemas
from tools.ci.selected_unit import schema_versions_match
from tools.serve_protocol.check_contract import Validator


def flatten(error):
    if not error.context:
        yield error
    for child in error.context:
        yield from flatten(child)


def path(error):
    return ''.join(f'[{part}]' if type(part) is int else '.' + part
                   for part in error.absolute_path).lstrip('.')


def compare(docs, native):
    assert schema_versions_match()
    report = {}
    for name, schema, wrap in schemas(docs):
        fields = {}
        validator = Validator(schema)
        for key, msg in cases():
            body = wrap(msg)
            initial = json.dumps(body, ensure_ascii=False)
            errors = list(validator.iter_errors(body))
            assert json.dumps(body, ensure_ascii=False) == initial
            expected = native[key].get('error', {}).get('param')
            assert bool(errors) == bool(expected), (key, name)
            if expected:
                if name == 'preflight':
                    expected = 'request.' + expected
                if name in ('stored', 'application'):
                    expected = expected.replace('messages[1]', 'data[0]')
                actual = {path(item) for top in errors for item in flatten(top)}
                assert expected in actual, (name, key, actual, expected)
            fields[key] = expected
        report[name] = fields
    return report


if __name__ == '__main__':
    file = Path(sys.argv[1]) if sys.argv[1:] else HERE/'native.json.gz'
    native = json.loads(gzip.decompress(file.read_bytes()))['results']
    result = compare(ROOT/'docs', native)
    if not sys.argv[1:]:
        proof = json.loads(gzip.decompress((HERE/'observations.json.gz').read_bytes()))
        assert proof['positions'] == result
    else:
        (file.parent/'paths.json').write_text(json.dumps(result, indent=2) + '\n')
    print('Verified 7 paths against native acceptance, error positions and unchanged inputs.')
