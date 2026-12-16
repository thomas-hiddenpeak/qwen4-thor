"""Recover completed Chat messages through the native replay encoder and both readers."""
import copy,hashlib,io,json,subprocess,sys,tarfile
from pathlib import Path
from dataclasses import asdict
from jsonschema import Draft202012Validator
w=Path(__file__).resolve().parent
root=w.parents[1]
sys.path.insert(0,str(root))
from tools.examples import chat_client as client
ev=root/'docs/evidence'
load=lambda p:json.loads(p.read_bytes())
samples={
    'function':load(ev/'serve-tool-stream-20261108/business-01/auto-json.wire'),
    'custom':load(ev/'serve-custom-tools-20261108/business-03/regex.wire'),
    'stored':load(ev/'serve-chat-storage-prefix-20261109/business-01/stream-stored.wire')}
with tarfile.open(ev/'serve-web-search-business-20261117/records.tar.gz') as t:
    samples['url']=json.load(t.extractfile('business-03/chat_json.wire'))
for sample in samples.values():
    sample['service_tier']='default'
def sample(name, finish='stop', scores=None, **fields):
    row=dict(id='chatcmpl_test',model='model',created=1,object='chat.completion',
        choices=[dict(index=0,finish_reason=finish,logprobs=scores,message=dict(role='assistant',**fields))],
        usage=dict(prompt_tokens=10,completion_tokens=5,total_tokens=15),service_tier='default')
    samples[name]=row
    return row
long='x'*32767+'中🌱'+'y'*33000
sample('unicode',content=long,reasoning_content='思考')
sample('function_call','function_call',content=None,function_call=dict(name='foo',arguments=json.dumps(dict(line=long))))
calls=[copy.deepcopy(s['choices'][0]['message']['tool_calls'][0]) for s in [samples['function'],samples['custom']]]
calls[0]['function']['arguments']=json.dumps(dict(message=long),ensure_ascii=False)
calls[1]['custom']['input']=long
sample('mixed','tool_calls',content=None,tool_calls=calls)
sample('audio',content=None,audio=dict(id='audio_a',data='AQID'*21000,transcript='早安',expires_at=42))
row=dict(token='x',logprob=-1,bytes=[120],top_logprobs=[])
sample('scores',content='x'*750,scores=dict(content=[row]*750,refusal=None))
sample('refusal',content=None,refusal='x',scores=dict(content=None,refusal=[row]))
sample('length','length',content='partial')
multiple=sample('multi',content='A')
multiple['choices'].append(dict(index=1,finish_reason='stop',message=dict(role='assistant',content='B'),logprobs=None))
blocked=sample('review','content_filter',content=None)
error=dict(type='error',code='not_executed',message='No score')
blocked.update(moderation=dict(input=error,output=error),q4t_moderation_usage=dict(input_tokens=3,output_tokens=1,model_steps=1))
spec=load(root/'docs/serve-transport-v1.schema.json')
chunk=Draft202012Validator({'$defs':spec['$defs'],'$ref':'#/$defs/chunk'})
names=list(samples)
data=[dict(completion=row,options=dict(include_usage=True,include_obfuscation=False)) for row in samples.values()]
raw=subprocess.check_output([w/'replay'],input=''.join(json.dumps(r)+'\n' for r in data).encode(),timeout=30)
node=r"""
import assert from 'node:assert/strict';
import {parseJsonWire,parseSseWire} from './tools/examples/js/chat_client.mjs';
import {readFileSync} from 'node:fs';
for (const {name,row,wire} of JSON.parse(readFileSync(0,'utf8'))) {
  const a=parseJsonWire(Buffer.from(JSON.stringify(row))).result;
  const b=parseSseWire(Buffer.from(wire)).result;
  if (name==='review') {assert.equal(a.message.content,null);assert.equal(b.message.content,'');a.message.content='';}
  delete a.metadata;
  assert.deepEqual(a,b,name);
}
"""
rows=[];log=[]
for name,line in zip(names,raw.splitlines(),strict=True):
    print(name,flush=True)
    row=samples[name]
    header,wire=json.loads(line).split('\r\n\r\n',1)
    assert 'text/event-stream' in header and wire.endswith('data: [DONE]\r\n\r\n') and wire.count('[DONE]')==1
    events=[json.loads(x[6:]) for x in wire.splitlines() if x.startswith('data: {')]
    for e in events:
        assert 'obfuscation' not in e
        chunk.validate(e)
    a=asdict(client.read_json(io.BytesIO(json.dumps(row).encode())))
    b=asdict(client.read_sse(io.BytesIO(wire.encode())))
    if name=='review':
        assert a['message']['content']==None and b['message']['content']==''
        a['message']['content']=''
    a['metadata']=None
    assert a==b,(name,list(k for k,v in a.items() if v!=b[k]))
    rows.append(dict(name=name,row=row,wire=wire))
    log.append(dict(name=name,events=len(events),source_sha256=hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest(),
                    wire_sha256=hashlib.sha256(wire.encode()).hexdigest()))
subprocess.run(['node','--input-type=module','-e',node],cwd=root,input=json.dumps(rows).encode(),check=True,timeout=30)
(w/'offline.json').write_text(json.dumps(log,indent=2)+'\n')
print('verified',len(log),sum(r['events'] for r in log))
