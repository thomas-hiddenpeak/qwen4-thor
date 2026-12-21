"""Check retained input pages under both publications and the project reader."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OLD = HERE.parent/'serve-history-function-contract-20261221'
BASE = '068037d886c746d4a8a995f3f0ff6f74b6f28fbd'
sys.path.insert(0, str(ROOT))
engine = runpy.run_path(str(OLD/'verify.py'))
pages = runpy.run_path(str(HERE/'cases.py'))


def corpus():
    # beta changes the transport, not the page definition.
    for conversation in (True,False):
        for case in pages['cases'](conversation):
            if case['beta']:
                continue
            schema = 'conversation_items' if conversation else (
                'agent_history_input_items_list' if case['multi'] else 'input_items_list')
            yield case['name'], schema, json.loads(case['raw']), case['ok']
    for name, page in pages['records']().items():
        for schema in ('input_items_list','agent_history_input_items_list'):
            if name == 'custom-inputs':
                continue
            item, = page['data']
            for label, fields in [('phase',dict(phase='unknown')), ('content',dict(content='text')),
                    ('mixed',dict(content=item['content'] + [
                        dict(type='output_text', text='reply', annotations=[], logprobs=[])]))]:
                yield name+'-'+label, schema, dict(page, data=[dict(item, **fields)]), False
    match = dict(id='m', type='mcp_approval_response', request_id='target',
                 approval_request_id='target', approve=True)
    for route in ('conversation_item','conversation_append','agent_history_input_items_list'):
        for target in ('target', 'conflict'):
            row = dict(match, request_id=target)
            value = row if route == 'conversation_item' else pages['page'](row)
            yield ('approval' if target == 'conflict' else 'match'), route, value, target == 'target'


def check(data, table):
    labels = [route+'/'+name for name,route,_,_ in table]
    assert data['cases'] == labels and len(labels) == len(set(labels)) == 213
    assert data['base'] == BASE
    for name,h in data['after']['files'].items():
        assert sha256((ROOT/'docs'/name).read_bytes()).hexdigest() == h
    for phase in ('before','after'):
        observed = data[phase]
        assert observed['standard'] == observed['bundle']
        for key in ('project','standard','bundle'):
            expected = [ok or (name=='approval' and key!='project') for name,_,_,ok in table]
            bits = observed[key]
            assert len(bits) == len(table) and all(type(v) is bool for v in bits)
            rejects = [n for n,a,b in zip(labels,bits,expected) if b and not a]
            accepts = [n for n,a,b in zip(labels,bits,expected) if a and not b]
            print(phase,key,len(bits),'unexpected refusal',len(rejects),'unexpected acceptance',len(accepts))
            if phase == 'after':
                assert not rejects and not accepts, (rejects, accepts)
            else:
                assert len(rejects) == 12 and all('/read-' in n or '/agents-' in n for n in rejects)
                assert len(accepts) == (5 if key=='project' else 0) and all(n.endswith('/approval') for n in accepts)


def run():
    cli = argparse.ArgumentParser()
    cli.add_argument('--contract', action='store_true')
    cli.add_argument('--baseline', type=Path)
    cli.add_argument('--save', type=Path)
    args = cli.parse_args()
    table = list(corpus())
    if args.save:
        assert args.contract and args.baseline
        data = dict(base=BASE, cases=[route+'/'+name for name,route,_,_ in table],
                    before=engine['compare'](args.baseline,table), after=engine['compare'](ROOT/'docs',table))
        with args.save.open('x') as output:
            json.dump(data, output, indent=2)
            output.write('\n')
    else:
        data = json.loads((HERE/'contracts.json').read_bytes())
        if args.contract:
            assert engine['compare'](ROOT/'docs',table) == data['after']
            if args.baseline:
                assert engine['compare'](args.baseline,table) == data['before']
    check(data,table)
    if args.contract:
        previous = json.loads((OLD/'comparison.json').read_bytes())['after']
        actual = engine['compare'](ROOT/'docs',list(engine['observations']()))
        assert all(actual[key] == previous[key] for key in ('standard','project','bundle'))
        print('235 earlier contract decisions unchanged for each validator')


if __name__ == '__main__':
    run()
