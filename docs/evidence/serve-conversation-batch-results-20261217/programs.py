"""Historical program children have a separate caller and private result binding."""
from pathlib import Path
import sys,json
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from compare import submit, validate, work


def cases():
    program=dict(type='program', caller_id='p')
    other=dict(program,caller_id='other')
    scope=dict(type='additional_tools',role='developer',tools=[
        dict(type='function',name='read',output_schema=dict(type='integer'))])
    call=dict(type='function_call',name='read',arguments='{}',caller=program,call_id='first')
    output=dict(type='function_call_output',output='anything',caller=program,call_id='first')
    implicit=dict(type='function_call_output',output='anything',caller=program)
    direct=dict(type='function_call',name='read',arguments='{}',call_id='another')
    for key,turn in [('opaque',[call,output]),('implicit',[call,implicit]),
                     ('direct',[call,dict(output,caller=dict(type='direct'))]),
                     ('parent',[call,dict(output,caller=other)]),
                     ('other-name',[call,dict(output,name='other')]),
                     ('implicit-parent',[call,dict(implicit,caller=other)]),
                     ('repeated',[call,output,output]), ('sibling',[call,direct,implicit]),
                     ('direct-implicit',[call,direct,dict(implicit,caller=dict(type='direct'))]),
                     ('direct-wrong-parent',[direct,dict(output,call_id='another')])]:
        yield key,dict(items=[scope,*turn])


if __name__=='__main__':
    phase=sys.argv[1]
    rows=dict(cases())
    if phase=='native':
        expected=dict(submit(rows))
        with (work/'program-native.json').open('x') as f:json.dump(expected,f)
    else:
        expected=json.loads((work/'program-native.json').read_bytes())
    data=dict(validate(rows))
    from tools.serve_protocol.response_tools import validate_stored_results
    for name,body in rows.items():
        if expected['conversation_create/'+name]['accepted']:
            assert validate_stored_results(body,history=[]) is False
    with (work/('program-'+('trial' if phase=='native' else phase)+'.json')).open('x') as f:json.dump(data,f)
    for k,r in expected.items():
        if k.startswith('conversation_create/'):print(k.split('/')[1],r['status'],r['param'],data[k]['accepted'])
