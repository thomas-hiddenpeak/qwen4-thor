"""Read completed history through the three SDK helpers, with negative controls."""
from collections import Counter
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
LEGACY = HERE.parent/'serve-message-append-history-20261220'
SCORE = 'message.output_text.logprobs'


def native():
    database = json.loads((HERE/'native.json').read_bytes())
    remaining = database.copy()
    def read(key, task):
        record = remaining.pop(key)
        assert record['task'] == task
        return record['reply']
    runpy.run_path(str(HERE/'native.py'))['exercise'](read)
    assert not remaining and len(database) == 179
    results = {key:obs['reply']['value'] for key,obs in database.items()
               if obs['reply']['status'] == 200 and not key.startswith('create/')}
    assert Counter(k.split('/')[0] for k in results) == {'inputs':20,'conversation':19}
    return results


def page(item):
    return dict(object='list', first_id=item['id'], last_id=item['id'], data=[item], has_more=False)


def rows(route):
    records = []
    single = route == 'single'
    inputs = route == 'inputs'
    for beta in ((False,True) if inputs else (False,)):
        def add(label, obj, valid=True, *, multi=False, include=None):
            selection = include or []
            item = obj['data'][-1]['id']
            records.append(dict(id='resp_parts' if inputs else 'conv_parts', item=item, include=selection,
                                name=('beta/' if beta else '')+label, code=200,
                                raw=json.dumps(obj['data'][-1] if single else obj), ok=valid,
                                multi=multi, beta=beta, start=True, save=False, after=False,
                                query=dict(limit=10,order='asc',include=selection)))
        for name, obj in native().items():
            if name.startswith('inputs/' if inputs else 'conversation/'):
                add('captured/'+name, obj)
        msg = dict(id='a', type='message', role='assistant', status='completed')
        text = dict(type='input_text', text='ok')
        reply = dict(type='output_text', text='中🌱', annotations=[])
        for name,parts,ok in (
                ('text',[text],True), ('missing',[dict(type='input_text')],False),
                ('invalid',[dict(text,text=False)],False), ('unexpected',[dict(text,extra=0)],False),
                ('unknown',[text,dict(type='constructor')],False),
                ('cache-null',[dict(text,prompt_cache_breakpoint=None)],False),
                ('old-scores',[reply],True), ('missing-answer',[dict(type='output_text',annotations=[])],False),
                ('no-annotations',[dict(type='output_text',text='ok')],False),
                ('missing-refusal',[dict(type='refusal')],False),
                ('mixed',[text,reply],False), ('reversed',[reply,text],False),
                ('mixed-refusal',[text,dict(type='refusal',refusal='no')],False),
                ('omitted-tag',[dict(text='x')],False)):
            # A missing tag was already rejected by the earlier helper.
            add('message/'+name, page(dict(msg,content=parts)), ok)
        add('wrong-role',page(dict(msg,role='user',content=[reply])),False)
        for kind in ('function_call_output','custom_tool_call_output'):
            row = dict(type=kind,id='result',call_id='c')
            fn = kind == 'function_call_output'
            if fn or inputs:
                row['status'] = 'completed'
            for name,value,ok in (
                    ('plain','[{"type":"unknown"}]',True), ('text',[text],True),
                    ('null',[dict(text,text=None)],False), ('cache-null',[dict(text,prompt_cache_breakpoint=None)],fn),
                    ('ttl',[dict(text,prompt_cache_breakpoint=dict(mode='explicit',ttl='never'))],False),
                    ('unknown',[text,dict(type='unknown')],False), ('generated',[reply],False),
                    ('refusal',[dict(type='refusal',refusal='no')],False)):
                add(kind+'/'+name,page(dict(row,output=value)),ok)
        for position in (0,2,3):
            ref = dict(type='file_path',file_id='file',index=position)
            add('index/'+str(position),page(dict(msg,content=[dict(reply,annotations=[ref])])),position<=2)
        for name,score,ok in (
                ('valid',dict(token='a',bytes=[97],logprob=-1,top_logprobs=[]),True),
                ('partial',dict(token='a'),False),
                ('bytes',dict(token='a',bytes=[256],logprob=0,top_logprobs=[]),False),
                ('nested',dict(token='a',bytes=[97],logprob=0,top_logprobs=[dict(token='x',bytes=[],logprob=1)]),False)):
            add('score/'+name,page(dict(msg,content=[dict(reply,logprobs=[score])])),ok,include=[SCORE])
        if inputs:
            result = dict(id='b',type='multi_agent_call_output',action='list_agents',call_id='c')
            for name,part,ok in (('output',dict(type='output_text',text='yes'),True),
                                 ('missing',dict(type='output_text'),False),('input',text,False)):
                add('agents/result/'+name,page(dict(result,output=[part])),ok,multi=True)
            agent = dict(msg,agent=dict(agent_name='worker'))
            add('agents/message/output',page(dict(agent,content=[dict(reply,logprobs=[])])),multi=True)
            add('agents/message/input',page(dict(agent,content=[text])),False,multi=True)
    assert len(records) == len({r['name'] for r in records})
    return records


def keyed():
    suite = runpy.run_path(str(LEGACY/'cases.py'))['fixtures']()
    entries = [case for case in suite['rows'] if case['name'].startswith(('metadata/','changed/','wrong-type/'))]
    assert len(entries)==82 and sum(c['expected'] for c in entries)==78
    return dict(suite, rows=entries)
