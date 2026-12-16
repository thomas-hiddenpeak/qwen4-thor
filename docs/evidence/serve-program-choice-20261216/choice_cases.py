"""Replay one real program and isolate out-of-scope dispatches without executing tools."""
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'.git').exists())
sys.path[:0] = [str(HERE), str(ROOT/'docs/evidence/serve-response-call-identity-20261214')]
import business


def cases():
    wire = json.loads(gzip.decompress((HERE/'http.json.gz').read_bytes()))
    first = json.loads(wire['dispatch']['body'])
    request = wire['dispatch']['request']
    follow = wire['answer']['request']
    saved = json.loads(wire['saved']['body'])
    frames = business.events(wire['answer']['body'])
    assert len(frames)==18 and frames[-1]['response']==saved
    child = business.child_of(first)
    direct = dict(child, id='fc_direct', call_id='call_direct')
    del direct['caller']
    rows = {}

    def add(label, req, resource, ok, events=(), after=None, lookup=False):
        body = (''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in events)
                if events else json.dumps(resource))
        rows[label] = dict(id=resource['id'], request=req, wire=body,
            start=after, stream=bool(events), valid=ok, status='completed',
            calls=[c['call_id'] for c in resource['output'] if c['type'] in ('function_call','custom_tool_call')],
            last=events[-1]['sequence_number'] if events else None, lookup=json.dumps(resource) if lookup else None)

    add('native-start',request,first,True)
    add('native-get',follow,saved,True)
    add('native-stream',follow,saved,True,frames)
    add('native-lookup',follow,saved,True,frames[:2],lookup=True)
    for n in range(17):
        add('native-resume-'+str(n),follow,saved,True,frames[n+1:],after=n)

    # Keep the real program output, replace just the final message with a direct action.
    # The request grants both callers to the function, then selects just the program.
    output = [saved['output'][0],direct]
    mixed = dict(type='allowed_tools', mode='auto',
                 tools=[business.CHOICE,dict(type='function',name='read_release')])
    for label,choice,ok in [('program',business.CHOICE,False), ('auto','auto',True), ('mixed',mixed,True)]:
        req = dict(follow,tool_choice=choice)
        stored = dict(saved,output=output,tool_choice=choice)
        events = [dict(e,response=dict(e['response'],tool_choice=choice)) for e in frames[:2]]+frames[2:4]
        common = dict(output_index=1,item_id=direct['id'])
        events.extend([
            dict(type='response.output_item.added',output_index=1,sequence_number=4,
                 item=dict(direct,status='in_progress',arguments='')),
            dict(type='response.function_call_arguments.delta',delta='{}',sequence_number=5,**common),
            dict(type='response.function_call_arguments.done',name=direct['name'],arguments='{}',sequence_number=6,**common),
            dict(type='response.output_item.done',output_index=1,sequence_number=7,item=direct),
            dict(type='response.completed',response=stored,sequence_number=8)])
        add(label+'-get',req,stored,ok)
        add(label+'-full',req,stored,ok,events)
        add(label+'-suffix',req,stored,ok,events[-1:],after=7)
        add(label+'-lookup',req,stored,ok,events[:3],lookup=True)

    custom = dict(type='custom_tool_call',id='ctc_test',name='note',call_id='call_note',input='text',status='completed')
    search = dict(type='tool_search_call',id='ts',call_id='find',execution='client',arguments={},status='completed')
    local = dict(type='shell_call',id='sh',call_id='sh_c',action=dict(commands=['pwd']),
                 environment=dict(type='local'),status='completed')
    interpreter = dict(type='code_interpreter_call',id='ci_1',container_id='box',code='pass',
                       status='completed',outputs=[])
    items = dict(direct=direct,custom=custom,search=search,shell=local,code_interpreter=interpreter,
                 file_search=dict(type='file_search_call',id='fs_a',status='completed',queries=['record']),
                 web_search=dict(type='web_search_call',id='ws_a',status='completed',
                                 action=dict(type='search',query='record')))
    tools = request['tools'] + [dict(type='custom',name='note'),dict(type='tool_search',execution='client'),
              dict(type='shell',environment=dict(type='local')),dict(type='file_search',vector_store_ids=['vs_a']),
              dict(type='web_search'),dict(type='code_interpreter',container=dict(type='auto'))]
    for name in ['programmatic_tool_calling','shell','file_search','web_search','code_interpreter']:
        choice = dict(type=name)
        req = dict(request,tools=tools,tool_choice=choice)
        for family,item in items.items():
            add(name+'-'+family,req,dict(first,tools=tools,tool_choice=choice,output=[item]),name==family)
        if name!='programmatic_tool_calling':
            add(name+'-program',req,dict(first,tools=tools,tool_choice=choice),False)
    return rows


if __name__=='__main__':
    import sdk
    config,file,run=sys.argv[1:]
    rows=cases()
    if run=='before':
        for r in rows.values():
            r['valid']=True
    data=sdk.run(json.loads(Path(config).read_bytes()), rows)
    with Path(file).open('x') as writer:
        json.dump(data,writer,separators=(',',':'))
    print({name:(sum(decisions.values()),len(decisions)-sum(decisions.values())) for name,decisions in data.items()})
