import json,subprocess
from pathlib import Path
b=Path(__file__).resolve().parent
def cases():
    text=lambda content:[dict(role='user',content=content)]
    part=lambda value:dict(type='input_text',text=value)
    for mode in ['responses','realtime']:
        for name,kind,fields in [
            ('spaces','string',dict(input='{{ x }}')),
            ('tab','string',dict(input='{{\tx}}')),
            ('unclosed','string',dict(input='hi {{x}')),
            ('brace','string',dict(input='a {{x}} {{')),
            ('unbalanced-end','string',dict(input='{{x}} }}')),
            ('undeclared','string',dict(input='{{x}}{{y}}')),
            ('unused','string',dict(instructions='prompt')),
            ('declared','input_text',dict(instructions='{{x}}')),
            ('repeated','string',dict(instructions='{{x}}',input=text('{{x}}{{x}}'))),
            ('parts','input_text',dict(input=text([part('with {{x}}')]))),
            ('not-text','string',dict(input=[dict(role='assistant',content=[
                dict(type='output_text',text='{{x}}',annotations=[])])])),
            ('image','input_image',dict(input=text([part('{{x}}')]))),
            ('file','input_file',dict(input=text('{{x}}'))),
            ('file-instructions','input_file',dict(instructions='{{x}}')),
            ('image-instructions','input_image',dict(instructions='{{x}}')),
            ('maxparts','string',dict(input='{{x}}'*1024)),
            ('parts-over','string',dict(input='{{x}}'*1025)),
            ('joined-over','string',dict(input=text([part('{{x}}'*1024),part('x')]))),
            ('typed-empty','string',dict(input=text([part('{{x}}'*1024),part('')]))),
            ('no-media-instructions','string',dict(input='value',instructions='{{x}}'))]:
            yield mode+'.name.'+name, dict(api=mode,request=fields,variables={'x':kind})
    for field in ['status','execution']:
        for label,where in [('call',0),('result',1)]:
            history=[dict(type='tool_search_call',arguments={},call_id='c'),
                     dict(type='tool_search_output',tools=[],call_id='c')]
            history[where][field]=None
            yield 'history.null.'+field+'.'+label, dict(request=dict(input=history),variables={})
if __name__=='__main__':
    rows=[dict(kind='validate',path=k,value=v) for k,v in cases()]
    raw=''.join(json.dumps(row)+'\n' for row in rows)
    result=subprocess.check_output([b/'registry',b/'objects'],input=raw.encode(),timeout=15)
    with (b/'names.jsonl').open('x') as f:
        for row,v in zip(rows,map(json.loads,result.splitlines()),strict=True):
            print(json.dumps([row,v]),file=f)
            print(row['path'],v['ok'],v['param'],v['message'][:45])
