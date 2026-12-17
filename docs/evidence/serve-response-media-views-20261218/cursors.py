"""Compare server page invariants with the published read and append schemas."""
from pathlib import Path
import gzip,json,sys
sys.path.insert(0,str(Path.cwd()))
from tools.serve_protocol.check_contract import Validator

def projections():
    wire=Path('docs/evidence/serve-response-media-sources-20261218/wire.json.gz')
    data=json.loads(gzip.decompress(wire.read_bytes()))
    image=json.loads(data['append-image.wire'])
    text=json.loads(data['append-file.wire'])
    read=json.loads(data['start.wire'])
    yield 'append-image',image,True
    yield 'append-file',text,True
    yield 'start',read,True
    a,b=read['data'][0],image['data'][0]
    make=lambda rows:dict(object='list',data=rows,first_id=rows[0]['id'] if rows else '',
                          last_id=rows[-1]['id'] if rows else '',has_more=False)
    yield 'asc',make([a,b]),True
    yield 'desc',make([b,a]),True
    yield 'empty',make([]),True
    yield 'empty-first',dict(make([]),first_id=a['id']),False
    yield 'empty-last',dict(make([]),last_id=b['id']),False
    yield 'empty-more',dict(make([]),has_more=True),False
    yield 'wrong-first',dict(make([a,b]),first_id=b['id']),False
    yield 'wrong-last',dict(make([b,a]),last_id=b['id']),False
    yield 'duplicate',make([a,b,a]),False
    yield 'interior',make([a,dict(a,id='x/y'),b]),False
    yield 'empty-id',make([dict(a,id='')]),False
    yield 'has-more',dict(make([a]),has_more=True),'get'
    for count in (20,21,100,101):
        yield str(count),make([dict(a,id='id_'+str(i)) for i in range(count)]),(
            True if count<=20 else 'get' if count<=100 else False)

def decisions(defs):
    for route in ('conversation_items','input_items_list','agent_history_input_items_list','conversation_append'):
        append=route=='conversation_append'
        name='conversation_items' if append and route not in defs else route
        validator=Validator({'$defs':defs,'$ref':'#/$defs/'+name})
        for label,value,expected in projections():
            yield dict(route=route,label=label,accepted=validator.is_valid(value),
                       expected=not append if expected=='get' else expected)

if __name__=='__main__':
    shape=json.loads(Path('docs/serve-application-v1.schema.json').read_bytes())['$defs']
    rows=list(decisions(shape))
    print(len(rows),sum(r['expected'] for r in rows),sum(r['accepted'] for r in rows))
    print('false rejects',[(r['route'],r['label']) for r in rows if r['expected'] and not r['accepted']])
    print('false accepts',sum(not r['expected'] and r['accepted'] for r in rows))
    Path(sys.argv[1]).write_text(json.dumps(rows,indent=2)+'\n')
