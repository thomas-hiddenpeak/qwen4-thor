"""Compare public history, new write and append contracts on native observations."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MEDIA = HERE.parent/'serve-function-media-continuation-20261221'
APP = 'serve-application-v1.schema.json'
BUNDLE = 'serve-openapi-bundle-v1.json'
BASE = '182aa57a57622eb4e72024c11c22e14430054272'


def observations():
    records = json.loads((HERE/'references.json').read_bytes())
    def read(key, task):
        record = remaining.pop(key)
        assert record['task'] == task, key
        return record['reply']
    remaining = records.copy()
    runpy.run_path(str(HERE/'references.py'))['exercise'](read)
    assert len(records) == 32 and not remaining
    for key, observation in records.items():
        reply = observation['reply']
        if reply['status'] != 200:
            continue
        if key.endswith(('-source', '-resolve')):
            yield key, 'input_items_list', reply['value'], True
            yield key, 'agent_history_input_items_list', reply['value'], True
        elif key.endswith('-item'):
            yield key, 'conversation_item', reply['value'], True
        elif key.endswith('-list'):
            yield key, 'conversation_items', reply['value'], True
        elif key.endswith(('-explicit', '-implicit', '-literal')):
            yield key, 'conversation_append', reply['value'], True

    vectors = runpy.run_path(str(MEDIA/'cases.py'))
    native = json.loads((MEDIA/'native.json').read_bytes())
    vectors['validate'](native)
    creations = json.loads((HERE/'creation.json').read_bytes())
    runpy.run_path(str(HERE/'creation.py'))['check'](creations)
    for key, row in vectors['cases']().items():
        if row['route'] == 'bound':
            continue
        reply = native[key]
        append = row['route'] == 'append'
        expected = reply['status'] == 200
        if append:
            body = creations[key]['body']
            yield key, 'conversation_items_create', body, expected
            yield key, 'conversation_create', body, expected
            if expected:
                yield key, 'conversation_append', reply['value'], True
        else:
            yield key, 'response_create', row['body'], expected
            if expected:
                yield key, 'input_items_list', reply['value'], True
                yield key, 'agent_history_input_items_list', reply['value'], True
        if key.startswith('function_call/') and not append:
            item = dict(row['body']['input'][0], id='f', status='completed')
            yield key, 'conversation_item', item, expected
            page = dict(object='list', first_id='f', last_id='f', has_more=False, data=[item])
            yield key, 'conversation_items', page, expected
            yield key, 'conversation_append', page, native[key[:-6]+'append']['status'] == 200


def compare(folder, table):
    from jsonschema import Draft202012Validator
    from tools.serve_protocol.check_contract import Validator
    documents = {k: (folder/k).read_bytes() for k in (APP, BUNDLE)}
    app = json.loads(documents[APP])
    bundle = json.loads(documents[BUNDLE])
    # The self-contained OpenAPI rewrites local references. Use that root
    # for bundled cases. Do not resolve any URI over the network.
    result = dict(files={k:sha256(v).hexdigest() for k,v in documents.items()})
    for name, cls, root, prefix in [
            ('standard', Draft202012Validator, app, '#/$defs/'),
            ('project', Validator, app, '#/$defs/'),
            ('bundle', Draft202012Validator, bundle, '#/components/schemas/'+APP+'/$defs/')]:
        validators = {key:cls(dict(root, **{'$ref':prefix+key})) for key in {k for _, k, _, _ in table}}
        result[name] = [validators[k].is_valid(value) for _,k,value,_ in table]
    return result


def verify(data, table):
    labels = [name+'/'+key for key,name,_,_ in table]
    assert len(labels) == len(set(labels)) == 235 and data['cases'] == labels
    assert data['source'] == BASE
    for phase in ('before','after'):
        row = data[phase]
        assert row['bundle'] == row['standard']
        assert sum(a != b for a,b in zip(row['standard'], row['project'])) == 9
        for engine in ('standard','project','bundle'):
            bits = row[engine]
            assert len(bits) == len(table) and all(type(x) is bool for x in bits)
            # Canonical Base64 padding is a project extension, not a
            # standard JSON Schema rule. Keep both results visible.
            expected = [ok or (engine != 'project' and '/file-padding/' in key)
                        for key,_,_,ok in table]
            rejects = [labels[i] for i,(x,y) in enumerate(zip(bits,expected)) if y and not x]
            accepts = [labels[i] for i,(x,y) in enumerate(zip(bits,expected)) if x and not y]
            print(phase, engine, len(bits), 'false refusals', len(rejects), 'false accepts', len(accepts))
            if phase == 'after':
                assert not rejects and not accepts, (rejects, accepts)
            else:
                assert (len(rejects), len(accepts)) == (38, 19)
                assert 'conversation_item/null-item' in rejects
                assert 'conversation_items_create/function_call/image/append' in accepts
                assert 'response_create/function_call/explicit-detail/parent' in accepts
    for k in (APP, BUNDLE):
        assert data['before']['files'][k] != data['after']['files'][k]


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--contract', action='store_true')
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--save', type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    table = list(observations())
    if args.save:
        assert args.contract and args.baseline
        data = dict(source=BASE, cases=[name+'/'+key for key,name,_,_ in table],
                    before=compare(args.baseline, table), after=compare(ROOT/'docs', table))
        with args.save.open('x') as stream:
            json.dump(data, stream, indent=2)
            stream.write('\n')
    else:
        data = json.loads((HERE/'comparison.json').read_bytes())
        if args.contract:
            assert compare(ROOT/'docs', table) == data['after']
            if args.baseline:
                assert compare(args.baseline, table) == data['before']
    verify(data, table)
