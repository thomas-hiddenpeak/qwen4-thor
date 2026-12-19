"""Compare replay-only request contracts and stored receipts on either side of an upgrade."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[2]), str(HERE)]
from native import ROOT, session, success


def contracts():
    from jsonschema import Draft202012Validator
    from tools.serve_protocol.check_contract import Validator
    definitions = json.loads((HERE.parents[2] / 'docs/serve-application-v1.schema.json').read_bytes())['$defs']
    bundle = json.loads((HERE.parents[2] / 'docs/serve-openapi-bundle-v1.json').read_bytes())
    data = {}
    for route, path in [('conversation_create', ROOT), ('conversation_items_create', ROOT + '/{conversation_id}/items')]:
        schema = bundle['paths'][path]['post']['requestBody']['content']['application/json']['schema']
        all_docs = ({'$defs': definitions, '$ref': '#/$defs/' + route},
                    dict(components=bundle['components'], **schema))
        result = {}
        for role in ('user', 'developer', 'system'):
            for phase in ('commentary', 'final_answer'):
                request = dict(items=[dict(role=role, phase=phase, content='retained')])
                for op, extra in [('new', {}), ('lookup', dict(q4t_replay_only=True))]:
                    row = dict(request, **extra)
                    masks = [reader(doc).is_valid(row) for doc in all_docs
                             for reader in (Draft202012Validator, Validator)]
                    assert all(val == masks[0] for val in masks)
                    result['-'.join([role, phase, op])] = masks[0]
        bad_id = dict(id='msg_a\n', type='message', role='assistant', status='completed',
                      content=[dict(type='input_text', text='retained')])
        result['ending'] = [reader(doc).is_valid(dict(items=[bad_id])) for doc in all_docs
                            for reader in (Draft202012Validator, Validator)]
        data[route] = result
    return data


def receipts(work):
    from hashlib import sha256
    for binary in ('probe', 'after'):
        manifest = json.loads((work / (binary + '-link.json')).read_bytes())
        assert manifest['binary'] == sha256((work / binary).read_bytes()).hexdigest()
    request = dict(items=[dict(role='user', phase='commentary', content='retained')])
    lookup = dict(request, q4t_replay_only=True)
    with TemporaryDirectory(dir=work) as tmp:
        directory = Path(tmp) / 'objects'
        with session(work / 'probe', directory) as call:
            created = success(call('POST', path=ROOT, key='create', body=request))
            other = success(call('POST', path=ROOT, body={}))
            path = ROOT + '/' + other['id'] + '/items'
            appended = success(call('POST', path=path, key='append', body=request))
        with session(work / 'after', directory) as call:
            result = dict(created=created, appended=appended)
            for op, target in [('create', ROOT), ('append', path)]:
                def post(body, key=op):
                    return call('POST', path=target, body=body, key=key)
                result[op] = dict(found=post(lookup), missing=post(lookup, op + '_missing'),
                                  unkeyed=post(lookup, ''), fresh=post(request, op + '_new'),
                                  changed=post(dict(lookup, items=[dict(request['items'][0], content='changed')])))
        with session(work / 'after', directory) as call:
            result['page'] = success(call('GET', path=path))
            result['original'] = success(call('GET', path=ROOT + '/' + created['id'] + '/items'))
        return result


if __name__ == '__main__':
    print(json.dumps(contracts() if len(sys.argv) == 1 else receipts(Path(sys.argv[1]).resolve())))
