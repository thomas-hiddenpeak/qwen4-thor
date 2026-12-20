"""Cross-check replay-only acceptance separately from ordinary admission."""
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from jsonschema import Draft202012Validator
from tools.serve_protocol.check_contract import Validator, load_validators

check = load_validators()['conversation_items_create']
fixture = runpy.run_path(str(HERE/'cases.py'))
cases = fixture['fixtures']()
prospective = json.loads(gzip.decompress(fixture['recorded'](
    fixture['PHASES']/'observations.json.gz')))['native']['after']['rows']
native = [row for row in cases['rows'] if row['name'].startswith('history/')]
assert len(native) == 89
for row in native:
    assert check.is_valid(dict(row['body'], q4t_replay_only=True)) == row['expected'], row['name']
    observation = prospective[row['name'].removeprefix('history/')]
    assert check.is_valid(row['body']) == (observation['observed']['append'][0] == 200), row['name']
fresh = sum(result['observed']['append'][0] == 200 for result in prospective.values())
assert fresh == 41 and sum(row['expected'] for row in native) == 60
exact = next(row for row in cases['rows'] if row['name'] == 'legacy/exact')
assert not check.is_valid(exact['body']) and check.is_valid(dict(exact['body'], q4t_replay_only=True))
print('89 original batches, 41 new writes, 60 lookup forms and one cross-version readback')

# Both delivered schemas must describe the actual POSTs and their stored
# replies. JSON Schema alone cannot compare a citation with the part length.
docs = HERE.parents[1]
defs = json.loads((docs/'serve-application-v1.schema.json').read_bytes())['$defs']
bundle = json.loads((docs/'serve-openapi-bundle-v1.json').read_bytes())
for create in (True, False):
    route = 'conversation_create' if create else 'conversation_items_create'
    returned = 'conversation' if create else 'conversation_append'
    target = '/v1/conversations' + ('' if create else '/{conversation_id}/items')
    post = bundle['paths'][target]['post']
    request = post['requestBody']['content']['application/json']['schema']
    result = post['responses']['200']['content']['application/json']['schema']
    for forms in [
            [{'$defs':defs, '$ref':'#/$defs/'+k} for k in (route, returned)],
            [dict(components=bundle['components'], **schema) for schema in (request, result)]]:
        for reader in (Draft202012Validator, Validator):
            send, receive = map(reader, forms)
            for row in cases['rows']:
                name, body = row['name'], row['body']
                if name.startswith(('reference/', 'wrong-type/')):
                    assert not send.is_valid(dict(body, q4t_replay_only=True)), name
                if not name.startswith('metadata/') or name.endswith('/create') != create:
                    continue
                send.validate(dict(body, q4t_replay_only=True))
                receive.validate(row['reply'])
                case = name.split('/')[1]
                allowed = {'valid', 'empty'}
                if reader is Draft202012Validator:
                    allowed |= {'utf16', 'utf8', 'url_zero', 'file_oversize', 'container_oversize'}
                assert send.is_valid(body) == (case in allowed), name
                if not create:
                    assert not receive.is_valid(dict(row['reply'], has_more=True)), name
                    if reader is Validator:
                        assert not receive.is_valid(dict(row['reply'], first_id='other')), name
print('Both schemas and both validators match the 78 keyed lookups and replies')

links = json.loads(gzip.decompress((HERE/'upgrade.json.gz').read_bytes()))['links']
for unit in ('responses_input.cpp', 'responses_item_shape.cpp'):
    source = subprocess.check_output(['git', 'show', '7f2f9540df4a3052d9c74622a3ba0e9bc1a12480:src/server/'+unit],
                                    cwd=HERE.parents[2])
    assert fixture['sha256'](source).hexdigest() == links['early']['inputs'][unit]
