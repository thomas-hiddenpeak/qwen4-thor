"""Verify captured message defaults, explicit nulls and the two public error paths."""
import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIELDS = {
    'null_metadata': {'metadata': None},
    'null_attachments': {'attachments': None},
    'both_null': {'metadata': None, 'attachments': None},
    'explicit_values': {'metadata': {'project': '研发'}, 'attachments': []},
    'bad_metadata': {'metadata': 37},
    'bad_attachments': {'attachments': {}},
}


def main(schema_path=None):
    source = json.loads((HERE/'source.json').read_bytes())
    native = (HERE/'focused.txt').read_text()
    assert '3 tests, 3 passed, 0 failed, 0 skipped' in native
    for name in source['tests']:
        assert '[PASS] '+name in native
    assert source['model_starts'] == 0 and source['device_registrations'] == 0
    wires = (HERE/'messages.jsonl').read_bytes()
    assert hashlib.sha256(wires).hexdigest() == source['wire_sha256']
    rows = [json.loads(line) for line in wires.splitlines()]
    assert len(rows) == 12 and {(r['entry'],r['case']) for r in rows} == {
        (entry, name) for entry in ('seed','post') for name in FIELDS}
    if schema_path:
        from jsonschema import Draft202012Validator
        raw = schema_path.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == source['official_schema_sha256']
        components = json.loads(raw)['components']
    for row in rows:
        name, entry = row['case'], row['entry']
        fields = FIELDS[name]
        valid = not name.startswith('bad_')
        if schema_path:
            message = dict(fields,role='user',content='record')
            schema = 'CreateMessageRequest' if entry == 'post' else 'CreateThreadRequest'
            payload = message if entry == 'post' else {'messages':[message]}
            spec = {'$ref':'#/components/schemas/'+schema,'components':components}
            assert Draft202012Validator(spec).is_valid(payload) == valid
        body = row['result']
        if valid:
            assert row['status'] == 200 and body['role'] == 'user' and body['status'] == 'completed'
            assert body['id'].startswith('msg_') and body['thread_id'].startswith('thread_')
            assert body['metadata'] == fields.get('metadata', {})
            assert body['attachments'] == fields.get('attachments', [])
        else:
            prefix = 'messages[0].' if entry == 'seed' else ''
            assert row['status'] == 400 and body == {'param':prefix+name.removeprefix('bad_')}
    print('12 field cases and three native contracts verified.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--schema', type=Path)
    main(parser.parse_args().schema)
