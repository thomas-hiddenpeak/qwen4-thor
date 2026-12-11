import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {pathToFileURL} from 'node:url';

const plan=JSON.parse(readFileSync(0,'utf8'));
const {loadSdk}=await import(pathToFileURL(plan.sdkLoader));
const {OpenAI}=loadSdk(plan.sdk,plan.version);
const base=new URL(plan.base);
assert.equal(base.origin,'http://127.0.0.1:'+base.port);
assert.equal(base.pathname,'/v1');
const hash=value=>createHash('sha256').update(value).digest('hex');
const write=(name,value)=>writeFileSync(join(plan.output,name),value,{flag:'wx',mode:0o600});
const exchanges=[];
let operation;
async function wire(url,init) {
  const address=new URL(url instanceof Request?url.url:url);
  assert.equal(address.origin,base.origin);
  assert.ok(operation && exchanges.every(item=>item.label!==operation));
  const response=await fetch(url,init);
  const body=Buffer.from(await response.clone().arrayBuffer());
  assert.ok(body.length<=2*1024*1024);
  write(operation+'.wire',body);
  exchanges.push({label:operation,status:response.status,path:address.pathname,bytes:body.length,
    sha256:hash(body),quota:Object.fromEntries([...response.headers].filter(([n])=>n.startsWith('x-ratelimit-')))});
  return response;
}
function client(key) {
  return new OpenAI({apiKey:key,baseURL:plan.base,maxRetries:0,timeout:90000,fetch:wire});
}
const owner=client(plan.key),peer=client(plan.peer);
const messages=[{role:'user',content:'请调用 read_project_audio 读取本项目授权的录音。'}];
const tools=[{type:'function',function:{name:'read_project_audio',description:'Read the authorized recording from the project fixtures.',
    parameters:{type:'object',properties:{},additionalProperties:false},strict:true}}];
operation='request_tool';
const first=await owner.chat.completions.create({model:'qwen3.8-flash-next',messages,
  temperature:0,max_tokens:96,chat_template_kwargs:{enable_thinking:false},parallel_tool_calls:false,
  tools,
  tool_choice:{type:'function',function:{name:'read_project_audio'}}});
assert.equal(first.choices.length,1);
const choice=first.choices[0];
assert.equal(choice.finish_reason,'tool_calls');
const calls=choice.message.tool_calls;
assert.equal(calls.length,1);
const [call]=calls;
assert.equal(call.type,'function');
assert.equal(call.function.name,'read_project_audio');
assert.deepEqual(JSON.parse(call.function.arguments),{});
assert.ok(call.id);
const recording=readFileSync(plan.audio);
assert.equal(hash(recording),plan.audioSha);
const meta={mime_type:'audio/wav',sha256:hash(recording),bytes:recording.length};
messages.push({role:'assistant',content:choice.message.content??null,tool_calls:calls},
  {role:'tool',tool_call_id:call.id,content:JSON.stringify(meta)},
  {role:'user',content:[{type:'text',text:'录音中被描述为几乎停滞的事情是什么？只回答对应的两个汉字，不要解释。'},
    {type:'input_audio',input_audio:{format:'wav',data:recording.toString('base64')}}]});
operation='audio_answer';
const answer=await owner.chat.completions.create({model:'qwen3.8-flash-next',messages,
  temperature:0,max_tokens:64,tools,tool_choice:'none',chat_template_kwargs:{enable_thinking:false}});
assert.equal(answer.choices.length,1);
assert.equal(answer.choices[0].finish_reason,'stop');
const spoken=answer.choices[0].message.content;
assert.equal(spoken,'交易');
const usage=answer.usage;
assert.equal(usage.total_tokens,usage.prompt_tokens+usage.completion_tokens);
const audio=usage.q4t_audio_preparation;
assert.ok(audio.input_tokens>audio.audio_tokens && audio.output_tokens>0);
assert.ok(usage.prompt_tokens>audio.input_tokens && usage.completion_tokens>audio.output_tokens);
assert.equal(audio.audio_tokens,55);
assert.equal(usage.prompt_tokens_details.audio_tokens,audio.audio_tokens);
operation='peer_models';
const publicModels=await peer.models.list();
assert.ok(publicModels.data.some(x=>x.id==='qwen3.8-flash-next'));
assert.deepEqual(exchanges.map(x=>x.status),[200,200,200]);
write('sdk.json',JSON.stringify({status:'PASS',sdk:plan.version,sourceHash:hash(recording),recordingBytes:recording.length,
  call:call.id,tool:call.function.name,tool_executions:1,answer:spoken,usage,peer:publicModels.data.map(x=>x.id),exchanges},null,2)+'\n');
