// Exercise widgets, notices and their persisted records through a real ChatKit session.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let line = '';
for await (const chunk of process.stdin) {
  line += chunk;
  assert.ok(Buffer.byteLength(line) <= 16384);
}
const p = JSON.parse(line);
const endpoint = new URL(p.base);
assert.equal(endpoint.protocol, p.managedLoopback === true ? 'http:' : 'https:');
assert.equal(endpoint.hostname, '127.0.0.1');
assert.equal(endpoint.pathname, '/v1');
const record = readFileSync(p.record);
assert.equal(createHash('sha256').update(record).digest('hex'), p.record_sha256);
const revision = JSON.parse(record).publication.publication_revision;
assert(Number.isSafeInteger(revision));
const {OpenAI,version} = loadSdk(p.sdk);
const sdkCalls = [];
async function sdkFetch(resource, options) {
  const url = new URL(resource.url ?? resource);
  assert.equal(url.origin, endpoint.origin);
  assert.ok(url.pathname.startsWith('/v1/') && sdkCalls.length < 6);
  const reply = await fetch(resource, options);
  const trace = reply.headers.get('x-request-id');
  assert.match(trace ?? '', /^req-[a-f0-9]{32}$/);
  const call = {path:url.pathname, status:reply.status, trace};
  if (url.pathname.endsWith('/items') && reply.ok) {
    const raw = Buffer.from(await reply.clone().arrayBuffer());
    assert.ok(raw.length > 0 && raw.length <= 1048576);
    call.capture = 'management.json';
    call.sha256 = createHash('sha256').update(raw).digest('hex');
    writeFileSync(join(p.output, call.capture), raw, {flag:'wx', mode:0o600});
  }
  sdkCalls.push(call);
  return reply;
}
const client = apiKey => new OpenAI({
  apiKey, baseURL:p.base, maxRetries:0, timeout:75000, fetch:sdkFetch
});
const owner = client(p.key), peer = client(p.other);
const sources = {
  wire: [
    "const child={type:'Text',id:'label',value:'Checking'};",
    "const meta={unused:null,children:null,values:[null,false,0,{},[]]};",
    "const card={type:'Card',children:[child],record_meta:meta};",
    "streamWidget({...card,key:null});streamWidget(card);",
    "const row={...child,key:null,value:String(actionContext.state_variables.revision),extra:{unused:null,children:null}};",
    "streamWidgetComponent('label',row);streamWidget({...card,theme:'light',children:[row]});",
    "text({notices:[{level:'info',message:'No title'},{level:'info',message:'Cleared',title:null},",
    "{level:'info',message:'Empty',title:''},{level:'info',message:'Read',title:'Project record'}]});"
  ].join(''),
  inspect: [
    "const widget=actionContext.sender.widget;",
    "if(widget.record_meta.unused!==null||widget.children[0].key!==null)throw Error('stored widget changed');",
    "text({title:'Record '+widget.children[0].value});"
  ].join(''),
  sync: "text({widget:actionContext.action.payload});"
};
const file = await owner.files.create({purpose:'user_data',
  file:new File([JSON.stringify({actions:sources})], 'widget-actions.json', {type:'application/json'})});
const workflow = await owner.beta.agents.create({model:p.model,reasoning:{effort:'none'},
  metadata:{q4t_chatkit_actions_file:file.id}});
const grant = await owner.beta.chatkit.sessions.create({workflow:{id:workflow.id,state_variables:{revision}},
  user:'project-reader',rate_limits:{max_requests_per_1_minute:60}});
const captures=[];
async function browser(label,type,params) {
  const result=await fetch(p.base+'/chatkit',{method:'POST',signal:AbortSignal.timeout(75000),
    headers:{Authorization:'Bearer '+grant.client_secret,'Content-Type':'application/json'},
    body:JSON.stringify({type,params})});
  const trace=result.headers.get('x-request-id');
  assert.match(trace||'',/^req-[a-f0-9]{32}$/);
  assert.equal(result.status,200,type);
  const raw=Buffer.from(await result.arrayBuffer());
  assert.ok(raw.length>0 && raw.length<=1048576);
  const stream=result.headers.get('content-type')?.includes('text/event-stream');
  const path=label+(stream?'.sse':'.json');
  writeFileSync(join(p.output,path),raw,{flag:'wx',mode:0o600});
  captures.push({type,label,trace,bytes:raw.length,path,sha256:createHash('sha256').update(raw).digest('hex')});
  if (!stream) return JSON.parse(raw);
  const events = raw.toString('utf8').split(/\r?\n/).filter(s=>s.startsWith('data: '))
    .map(s=>JSON.parse(s.slice(6)));
  assert.ok(events.length && events.every(event=>event.type!=='error'));
  return events;
}
const events=await browser('open','threads.create',{input:{attachments:[],inference_options:{},
  content:[{type:'input_text',text:'Compute 17 plus 25. Reply only with the integer.'}]}});
const thread=events.find(e=>e.type==='thread.created').thread.id;
const answer=events.find(e=>e.type==='thread.item.done' && e.item.type==='assistant_message').item.content.map(c=>c.text).join('').trim();
assert.equal(answer,'42');
const action=(type,payload=null,item_id=null)=>({thread_id:thread,item_id,action:{type,payload}});
const result=await browser('widget','threads.custom_action',action('wire'));
const edited=result.filter(e=>e.type==='thread.item.updated').map(e=>e.update);
assert.deepEqual(edited.map(e=>e.type),['widget.component.updated','widget.root.updated']);
assert.deepEqual(edited[0].component.extra,{children:null});
assert.equal(edited[0].component.value,String(revision));
assert(!Object.hasOwn(edited[0].component,'key'));
const widget=result.find(e=>e.type==='thread.item.done'&&e.item.type==='widget').item;
assert.deepEqual(edited[1].widget,widget.widget);
assert.deepEqual(widget.widget.record_meta,{children:null,values:[false,0,{},[]]});
const notices=result.filter(e=>e.type==='notice');
assert.deepEqual(notices.map(n=>[Object.hasOwn(n,'title'),n.title??null]),
  [[false,null],[false,null],[true,''],[true,'Project record']]);
const observed=await browser('follow-up','threads.custom_action',action('inspect',null,widget.id));
assert.equal(observed.find(e=>e.type==='thread.updated').thread.title,'Record '+revision);
const synced=await browser('sync','threads.sync_custom_action',action('sync',
  {type:'Card',theme:'light',children:[],extra:{children:null,unused:null,allowed:false},key:null}));
assert.deepEqual(synced.updated_item.widget,{type:'Card',theme:'light',children:[],extra:{children:null,allowed:false}});
const items=await browser('items','items.list',{thread_id:thread,order:'asc'});
const stored=await owner.beta.chatkit.threads.listItems(thread,{order:'asc'});
const original=JSON.parse(stored.data.find(i=>i.id===widget.id).widget);
assert.deepEqual(original.record_meta,{unused:null,children:null,values:[null,false,0,{},[]]});
assert(Object.hasOwn(original.children[0],'key') && original.children[0].key===null);
assert.deepEqual(items.data.find(i=>i.id===widget.id).widget,widget.widget);
const header=await browser('thread','threads.get_by_id',{thread_id:thread});
assert.deepEqual(header.items.data.find(i=>i.id===widget.id).widget,widget.widget);
await assert.rejects(peer.beta.chatkit.threads.retrieve(thread),e=>e.status===404);
await owner.files.delete(file.id);
assert.equal(captures.length,6);
assert.equal(sdkCalls.length,6);
assert.equal(sdkCalls.filter(call=>call.capture==='management.json').length,1);
assert.equal(new Set([...captures,...sdkCalls].map(c=>c.trace)).size,12);
console.log(JSON.stringify({status:'PASS',version,revision,answer,widget_id:widget.id,thread,
  sdk_calls:sdkCalls,browser_calls:captures,notice_shapes:4,raw_management_retained:true,cross_client_status:404}));
