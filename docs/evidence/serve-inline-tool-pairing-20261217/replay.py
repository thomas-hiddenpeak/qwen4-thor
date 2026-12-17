"""Offline history replays. Fresh requests use the last Thor conversation with no model load."""
import gzip
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
import compare
from cases import identity
prior = here.parent/'serve-conversation-output-contracts-20261217'
discovery = here.parent/'serve-inline-discovery-20261217'


def real():
    business = json.load(gzip.open(prior/'observation.json.gz'))['after']['business']
    pages = business['pages']
    message, call, output = pages['corrected']
    assert call == business['call'] and output['call_id'] == call['call_id']
    result = dict(output)
    del result['call_id']
    for name,items in [
        ('complete', pages['completed']), ('corrected', pages['corrected']),
        ('waiting', pages['pending']), ('id-inferred', [message,call,result]),
        ('orphan', [message,output]), ('wrong-id', [message,call,dict(output,call_id='other')]),
        ('wrong-space', [message,call,dict(output,namespace='elsewhere')]),
        ('wrong-name', [message,call,dict(result,name='other')]),
        ('reused', [message,call,result,dict(output,id='result2')])]:
        yield 'tls-'+name, dict(input=items)


def previous():
    sys.path.insert(0, str(discovery))
    from importlib.util import spec_from_file_location, module_from_spec
    spec = spec_from_file_location("previous_cases", discovery/'cases.py')
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    from edges import rows
    stored = json.load(gzip.open(discovery/'observations.json.gz'))
    for table, fixture in [('native',module.cases()), ('edges-native',rows())]:
        for name, body in fixture:
            for route in ('responses','input_tokens'):
                key = route+'/'+name
                native = stored[table][key]
                assert stored['alternate']['discovery' if table=='native' else 'edge'][key] == native
                assert native['request'] == identity(body)
            yield table+'/'+name,body


if __name__ == '__main__':
    if sys.argv[1:] == ['--recheck']:
        captured = json.loads((compare.work/'replay.json').read_bytes())['native']
        assert not (set(compare.bodies()) & set(dict(real())))
        decisions = compare.validate(lambda: dict([*compare.bodies().items(),*real(),*previous()]), explicit=True)
        captured = json.loads((compare.work/'native.json').read_bytes()) | captured
        out = 'checked.json'
    else:
        captured = compare.native(lambda: dict(real()))
        decisions = compare.validate(lambda: dict([*real(),*previous()]))
        out = 'replay.json'
    with (compare.work/out).open('x') as f:
        json.dump(dict(native=captured, current=decisions), f)
    stored = json.load(gzip.open(discovery/'observations.json.gz'))
    for k,d in decisions.items():
        _,mode,fixture = k.split('/',2)
        if k in captured:
            target = captured[k]
            if k.startswith('public/create/'):
                print(k,target['status'],target['param'],target['message'][:50])
        else:
            table, name = fixture.split('/')
            target = stored[table][('responses' if mode=='create' else 'input_tokens')+'/'+name]
        if d['accepted'] != target['accepted']:
            print('difference',k,d['path'])
    print('fresh',len(captured),'prior',len(decisions)-len(captured))
