"""Exercise both application schemas against the actual frozen conversation pages."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_protocol.check_contract import Validator

BASE = '1d1234a8584ca932e5532a89ebdb18ac39fc3d41'
ROUTES = dict(responses='/v1/responses', input_tokens='/v1/responses/input_tokens',
              response_compact='/v1/responses/compact', conversation_create='/v1/conversations',
              conversation_items_create='/v1/conversations/{conversation_id}/items')
NAMES = ['response_create', 'input_tokens_request', 'response_compact', 'conversation_create',
         'conversation_items_create']


def docs(stage):
    for file in ('docs/serve-application-v1.schema.json', 'docs/serve-openapi-bundle-v1.json'):
        yield json.loads((ROOT/file).read_bytes() if stage == 'after' else
                         subprocess.check_output(['git', 'show', BASE + ':' + file], cwd=ROOT))


def cases(data):
    rows = sum((p['data'] for p in data['visible']), [])
    hidden = sum((p['data'] for p in data['masked']), [])
    for i in range(4):
        for form, group in [('visible', rows), ('masked', hidden), ('refs', data['refs']), ('raw', data['raw'])]:
            yield form + '-' + str(i), [group[i]]
    for key in ('mixed', 'duplicate', 'masked', 'extra'):
        yield key, data['controls'][key]['inputs']
    for key in ('visible', 'masked', 'refs', 'raw'):
        yield key + '-batch', {'visible': rows, 'masked': hidden, 'raw': data['raw'], 'refs': data['refs']}[key]
    image = dict(rows[2]['content'][1], image_url=None, file_id='file_sample')
    yield 'file_id', [dict(rows[2], content=[image])]
    yield 'wrong_role', [dict(rows[2], role='developer')]
    yield 'bad_status', [dict(rows[2], status='unknown')]
    yield 'bad_type', [dict(rows[2], content=[dict(image, type='image_url')])]
    yield 'output', [dict(rows[2], content=[image, dict(type='output_text', text='text', annotations=[])])]


def run(data, stage):
    application, bundle = docs(stage)
    report = {}
    for (name, path), definition in zip(ROUTES.items(), NAMES):
        local = Validator({'$defs': application['$defs'], '$ref': '#/$defs/' + definition})
        schema = bundle['paths'][path]['post']['requestBody']['content']['application/json']['schema']
        public = Validator(dict(components=bundle['components'], **schema))
        report[name] = {}
        for label, batch in cases(data):
            body = dict(items=batch) if name.startswith('conversation') else dict(model='cpu', input=batch)
            prior = deepcopy(body)
            actual = local.is_valid(body)
            assert actual == public.is_valid(body) and body == prior, (name, label)
            report[name][label] = actual
    return report


if __name__ == '__main__':
    history = json.loads(Path(sys.argv[1]).read_bytes())
    print(json.dumps({s: run(history, s) for s in ('before', 'after')}))
