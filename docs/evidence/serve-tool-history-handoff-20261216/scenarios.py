"""Construct decision-equivalent valid and damaged function/custom call histories."""
from copy import deepcopy
from pathlib import Path
import gzip
import json


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def fixture(request, result, events):
    stream = ''.join(f"event: {obj['type']}\r\ndata: {encode(obj)}\r\n\r\n" for obj in events)
    return dict(request=request, id=result['id'], saved=encode(result), after=-1, stream=stream)


def clients(source):
    rows = {}
    for family in ('function', 'custom'):
        custom = family == 'custom'
        kind, field, extra = (('custom_tool_call', 'input', 'arguments') if custom else
                              ('function_call', 'arguments', 'input'))
        tag = 'custom_tool_call_input' if custom else 'function_call_arguments'
        data = '原文' if custom else '{"name":"原文"}'
        for variant, patch in (('ok', {}), ('async', {'async': True}),
                               ('boundary', {'call_id':'索' * 85 + 'a'}),
                               ('wrong-key', {extra:'conflict'}), ('null-key', {extra: None}),
                               ('overlong', {'call_id': '索' * 85 + 'ab'}),
                               ('invalid-name', {'name':'lookup<tool>'}),
                               ('invalid-namespace', {'namespace':'a\nb'}),
                               ('null-async', {'async': None}),
                               ('alias-conflict', {'async': False, 'async_':True})):
            tool = dict(type=family, name=patch.get('name','lookup'))
            if variant=='async': tool['async']=True
            if 'namespace' in patch:tool=dict(type='namespace', name=patch['namespace'],tools=[tool])
            request = dict(model='qwen3.8-flash-next', input='read', stream=True, tools=[tool])
            item = dict(type=kind, id='item', call_id='tool_call', name='lookup',status='completed')
            item.update(patch); item[field] = data
            rid = 'resp_wire'
            result = dict(object='response',id=rid,model=request['model'],status='completed',output=[item])
            events = [
                dict(type='response.created',response=dict(id=rid)),
                dict(type='response.output_item.added', output_index=0,
                     item=dict(item, status='in_progress', **{field:''})),
                dict(type='response.'+tag+'.delta',item_id='item',output_index=0,delta=data),
                dict(type='response.'+tag+'.done',item_id='item',output_index=0,**{field:data}),
                dict(type='response.output_item.done',output_index=0,item=item),
                dict(type='response.completed',response=result)]
            for n, event in enumerate(events):event['sequence_number']=n
            for label, sent in (('stream',events),('recover',events[:1])):
                key=family+'/'+variant+'/'+label
                rows[key]=fixture(request,result,sent)
    # The original signed project-tool response exercises a typed program parent and namespace.
    raw=json.loads(gzip.decompress(Path(source).read_bytes()))['dispatch']
    for variant in ('ok','wrong-key'):
        result=json.loads(raw['body'])
        if variant!='ok':result['output'][1]['input']='other'
        request=dict(raw['request'],stream=True)
        rows['program/'+variant+'/recover']=fixture(request,result,[
            dict(type='response.created',response=dict(id=result['id']), sequence_number=0)])
    return rows
