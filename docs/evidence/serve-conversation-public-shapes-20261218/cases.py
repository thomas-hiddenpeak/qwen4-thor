"""Derive actual references and one-field faults from native conversation pages."""
from copy import deepcopy
import gzip
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
previous = HERE.parent/'serve-conversation-tool-receipts-20261218'
vectors = HERE.parents[2]/'tests/fixtures/responses_items/sdk_vectors.json'


def history():
    spec = importlib.util.spec_from_file_location('prior_cases',previous/'cases.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.fixtures()


def native():
    out={}
    for rows in json.loads(gzip.decompress((HERE/'native.json.gz').read_bytes())).values():
        records={r['label']:r for r in rows}
        for label,row in records.items():
            if not label.endswith('/replay'):
                continue
            name=label.split('/')[0]
            first=records[name+'/original']
            assert row['reply']==first['reply'] and row['status']==first['status']==200
            assert row['body']==dict(first['body'],q4t_replay_only=True)
            assert all(row[k]==first[k] for k in ('key','target')) and name not in out
            out[name]={k:first[k] for k in ('target','key','body','reply')}
    return out


def faults(value):
    if isinstance(value,dict):
        yield ['unknown'],dict(value, q4t_unknown=True)
        for k,v in value.items():
            if k in ('id','type'):
                continue
            yield [k],{**value,k:False if type(v) is not bool else 0}
            if k in ('arguments','parameters','input_schema'):
                continue
            for path,other in faults(v):
                yield [k]+path,{**value,k:other}
    elif isinstance(value,list):
        yield ['element'],value+[True]
        for index,v in enumerate(value):
            for path,other in faults(v):
                yield [str(index)]+path,value[:index]+[other]+value[index+1:]


def fixtures():
    dataset=history()
    rows=dataset['rows']
    actual=native()
    def add(label,source,item,expect):
        row=deepcopy(source)
        row['reply']['data']=[item]
        rows.append(dict(row,name=label,expected=expect))

    for name,source in actual.items():
        item=source['reply']['data'][0]
        add('archive/'+name,source,item,True)
        for path,other in faults(item):
            # These controls change valid booleans or unconstrained JSON.
            allowed = ((path == ['arguments'] and item['type']=='tool_search_call')
                       or (name == 'mcp' and path == ['tools','0','input_schema'])
                       or (name == 'function' and path == ['tools','0','strict']))
            add('shape/'+name+'/'+'.'.join(path),source,other,allowed)
    for vector in json.loads(vectors.read_bytes())['vectors']:
        if vector['shape']!='conversation_item' or vector['accepted']:
            continue
        key=vector['name'].split('_')[2]
        source=actual['web-search' if key=='web' else 'conversation_item_'+key+'_valid']
        item=deepcopy(vector['input'])
        if isinstance(item,dict) and 'id' in item:
            item['id']=source['reply']['first_id']
        add('sdk/'+vector['name'],source,item,False)
    assert len(set(row['name'] for row in rows))==len(rows)
    return dataset
