"""Validate evidence and both API documents using only the standard library."""
import gzip
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def read(name):
    p = HERE/name
    data = p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix=='.gz' else data)


def check_routes():
    app = 'serve-application-v1.schema.json'
    schemas = read(ROOT/'docs'/app)['$defs']
    bundled = read(ROOT/'docs/serve-openapi-bundle-v1.json')
    assert 'public_history_item' in schemas
    for spec, prefix in [(bundled, '#/components/schemas/'+app+'/$defs/'),
                         (read(ROOT/'docs/serve-openapi-v1.json'), app+'#/$defs/')]:
        items = '/v1/conversations/{conversation_id}/items'
        for path, method, name in [(items, 'post', 'conversation_append'),
                (items, 'get', 'conversation_items'),
                (items+'/{item_id}', 'get', 'conversation_item'),
                ('/v1/responses/{response_id}/input_items','get','agent_history_input_items_list')]:
            response = spec['paths'][path][method]['responses']['200']
            assert response['content']['application/json']['schema']=={'$ref':prefix+name}
    for defs in (schemas, bundled['components']['schemas'][app]['$defs']):
        for name in ('conversation_items', 'input_items_list','agent_history_input_items_list'):
            schema = defs[name]
            if '$ref' in schema:
                schema = defs[schema['$ref'].split('/')[-1]]
            assert schema['x-q4t-stored-page']=='response_item'
            assert schema['allOf'][0]['properties']['data']['maxItems']==100
        fields = defs['conversation_append']['allOf'][1]['properties']
        assert fields==dict(data=dict(maxItems=20),has_more=dict(const=False))


def verify():
    check_routes()
    report = read('reports.json.gz')
    assert len(report['commands'])==7 and not report['logs']['--check']
    counts = []
    for cmd in report['commands']:
        if cmd[-1]=='--check':
            continue
        log = report['logs'][cmd[-1]]
        assert log.rstrip().endswith('OK')
        counts.append(int(re.search(r'Ran (\d+) tests',log)[1]))
    assert sorted(counts)==[4,9,10,24,24,38]
    pairs = read('decisions.json.gz')
    for key, n, accepted in [('media',124,52),('cursors',76,37)]:
        before, after = (pairs[key][k] for k in ('before','after'))
        assert len(before)==len(after)==n
        assert len({(r['route'],r['label']) for r in after})==n
        assert sum(r['accepted'] for r in after)==accepted
        for a,b in zip(before,after,strict=True):
            assert a==dict(b,accepted=True) and b['accepted'] is b['expected']
        grouped = {}
        for row in after:
            grouped.setdefault(row['route'],{})[row['label']]=row['expected']
        assert len(grouped)==4
        for route, rows in grouped.items():
            if key=='media':
                assert len(rows)==31 and all(rows['original-'+t] for t in ('included','hidden','file'))
                for kind in ('function_call_output','custom_tool_call_output'):
                    assert rows[kind+'-opaque'] and not rows[kind+'-masked']
                assert not rows['two-images'] and not rows['no-source']
            else:
                assert len(rows)==19 and rows['empty'] and rows['20'] and not rows['101']
                assert rows['21']==rows['100']==rows['has-more']==(route!='conversation_append')
                assert not any(rows[t] for t in ('wrong-first','wrong-last','duplicate','empty-more'))
    print('PASS 200 decisions, 89 retained, 111 false accepts fixed, 109 contracts, 8 route bindings')


if __name__=='__main__':
    verify()
