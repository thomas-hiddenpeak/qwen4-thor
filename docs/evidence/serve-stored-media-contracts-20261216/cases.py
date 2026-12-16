from pathlib import Path
from hashlib import sha256
from copy import deepcopy
import json,subprocess
w=Path(__file__).resolve().parent
cases={}
def add(name,part):
    parts=[[part]] if isinstance(part,dict) else part
    messages=[dict(role='user',content=page) for page in parts]
    pages=[]
    for i,items in enumerate(parts):
        uid='chatmsg_'+sha256(f'media:{i}'.encode()).hexdigest()
        row=dict(id=uid,role='user',content=None,content_parts=deepcopy(items))
        texts=[p['text'] for p in items if 'text' in p]
        if texts:row['content']=''.join(texts)
        if any('video_frames'in p or not p.get('type') for p in items):
            row['original_content_parts']=deepcopy(items)
            projected=[]
            for p in items:
                if 'video_frames' in p:
                    projected.extend(dict(type='image_url',image_url={'url':v}) for v in p['video_frames'])
                    if 'prompt_cache_breakpoint' in p:projected[-1]['prompt_cache_breakpoint']=p['prompt_cache_breakpoint']
                elif 'text'in p:projected.append(dict(p,type='text'))
                else:projected.append(p)
            row['content_parts']=projected
        pages.append(dict(object='list',data=[row],first_id=uid,last_id=uid,has_more=i+1<len(parts)))
    assert name not in cases
    cases[name]=dict(pages=pages,messages=messages)
def audio(**values):return dict(type='input_audio',input_audio=values)
def file(**values):return dict(type='file',file=values)
a=audio(format='wav',data='AQ==')
b=file(file_id='file_x-y')
m=dict(mode='explicit',ttl='12h')
for key,part in [('audio',a),('file',b),('text',dict(type='text',text='你')),('untyped',dict(text='😃')),
        ('video',dict(type='video_frames',video_frames=['data:image/png;base64,AQ==']*2))]:
    for i,marker in enumerate([None,False,{},dict(mode='implicit'),dict(mode='explicit',ttl=None),
                              dict(mode='explicit',ttl='1d'),dict(m,unknown=True),dict(mode='explicit'),
                              dict(mode='explicit',ttl='30m'),m]):
        add(f'cache-{key}-{i}',dict(part,prompt_cache_breakpoint=marker))
for i,value in enumerate([{},dict(data='AQ=='),dict(format='mp3'),dict(format='wav',data=''),
                         dict(format='WAV',data='AQ=='),dict(format='wav',data=1),dict(format='ogg',data='AQ=='),
                         dict(format='wav',data='AQ==',x=True),dict(format='wav',data='AB=='),
                         dict(format='mp3',data='AA=='),dict(format='wav',data='AQ'),dict(format='wav',data='AQ==\n'),
                         dict(format='mp3',data=None),dict(format='wav',data='AAEC')]):
    add(f'audio-{i}',audio(**value))
for i,value in enumerate([{},dict(file_id='a',file_data='AQ=='),dict(file_id=None),dict(file_id=''),
                         dict(file_id='a'*128),dict(file_id='a'*129),dict(file_id='file/x'),dict(file_id='a\n'),
                         dict(file_url='https://invalid.test'),dict(file_id='a',filename=''),dict(file_id='a',filename=None),
                         dict(file_data='AQ==',filename='x\n'),dict(file_id='a',filename='中'*341),
                         dict(file_id='a',filename='中'*342),dict(file_data='AQ==',filename='文.pdf'),
                         dict(file_data='data:Application/PDF;CHARSET=UTF-8;BASE64,AQ=='),
                         dict(file_data='data:application/pdf,AQ=='),dict(file_data='data:x/y/z;base64,AQ=='),
                         dict(file_data='data:;base64,AQ=='),dict(file_data='data:application/pdf;base64,AB=='),
                         dict(file_data='data:application/pdf;base64,AQ=='),dict(file_data=23),
                         dict(file_data='abc'),dict(file_data='AAEC'),dict(file_data='!$#/'),
                         dict(file_data='AAA='),dict(file_data='AAB='),dict(file_data='AQ==',file_id=None),
                         dict(file_data='data:x/'+'y'*253+';base64,AQ=='),dict(file_data='data:x/'+'y'*254+';base64,AQ==')]):
    add(f'file-{i}',file(**value))
add('eight',[[a]*4,[a]*4]);add('nine',[[a]*4,[a]*5])
add('combination',[[a,b],[dict(a,prompt_cache_breakpoint=m),file(file_data='AQ==',filename='a.pdf')]])
payload=''.join(json.dumps(dict(model='qwen3.8-flash-next',messages=c['messages']))+'\n'for c in cases.values())
native=subprocess.run([w/'probe'],input=payload,text=True,capture_output=True)
print(native.stderr[:125])
native.check_returncode()
raw=native.stdout.splitlines()
assert len(raw)==len(cases)
for case,decision in zip(cases.values(),raw):
    assert decision=='accept' or decision.startswith('reject ')
    case['native']=decision
(w/'cases.json').write_text(json.dumps(cases,ensure_ascii=False))
print(len(cases),[k for k,v in cases.items()if v['native']=='accept'])
