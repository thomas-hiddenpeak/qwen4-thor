// Leave a real client callback pending and complete it after the managed service recovers.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {setTimeout as delay} from 'node:timers/promises';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const chunk of process.stdin) {
  input += chunk;
  assert.ok(Buffer.byteLength(input) <= 16384);
}
const p = JSON.parse(input);
const base = new URL(p.base);
assert.equal(base.protocol, 'http:');
assert.equal(base.hostname, '127.0.0.1');
assert.deepEqual(Object.keys(p.selection).sort(), ['path','revision','revision_label']);
assert.equal(p.selection.revision_label, 'rev' + p.selection.revision);
const {OpenAI,version} = loadSdk(p.sdk);
assert.equal(version,'7.47.0');
const sdk = key => new OpenAI({baseURL:p.base,apiKey:key,maxRetries:0,timeout:90000});
const owner = sdk(p.owner).beta.agents, peer = sdk(p.other).beta.agents;
const hash = value => createHash('sha256').update(JSON.stringify(value)).digest('hex');
async function state(id, desired) {
  const until = Date.now() + 70000;
  let current = await owner.sessions.retrieve(id);
  while (current.status === 'in_progress' && Date.now() < until) {
    await delay(300);
    current = await owner.sessions.retrieve(id);
  }
  assert.equal(current.status,desired);
  return current;
}
function selection(current) {
  assert.equal(current.required_actions.length,1);
  const [a]=current.required_actions;
  assert.equal(a.name,'select_project_record');
  assert.deepEqual(a.arguments,{});
  assert.match(a.call_id,/^call_p_[0-9a-f]{56}$/);
  return {id:current.id,turn:a.turn_id,call:a.call_id};
}
function inspect(items) {
  for (const item of items) {
    assert.ok(!['program','program_output'].includes(item.type) && !item.type.startsWith('mcp_'));
    assert.ok(!Object.hasOwn(item,'caller') && !Object.hasOwn(item,'fingerprint'));
  }
}
if (p.phase === 'prepare') {
  const agent = await owner.create({model:'qwen3.8-flash-next',reasoning:{effort:'none'},
    instructions:'For a release question use q4t_builtin_program to execute the given JavaScript once. ' +
      'After the program returns, respond with its release identifier.',
    tools:[{type:'programmatic_tool_calling'},{type:'function',name:'select_project_record',
      description:'Read the actual local publication record selected by the client.',
      parameters:{type:'object',properties:{},required:[],additionalProperties:false}}]});
  const code='const r=await tools.select_project_record({}); text(r.revision_label);';
  const created=await owner.sessions.create({agent_id:agent.id,environment:{type:'none'},
    input:'Which release is registered? Execute exactly this JavaScript in one program call: '+code});
  const pending=selection(await state(created.id,'requires_action'));
  const items=(await owner.sessions.turns.items.list(pending.turn,{session_id:pending.id,order:'asc'})).data;
  inspect(items);
  assert.equal(items.filter(i=>i.type==='function_call' && i.call_id===pending.call).length,1);
  assert.equal(items.filter(i=>i.type==='function_call_output').length,0);
  await assert.rejects(peer.sessions.retrieve(pending.id),e=>e.status===404);
  process.stdout.write(JSON.stringify({sdk:version,...pending,history:hash(items),pending_items:items.length,
    pending_results:0,peer:404,phase:'prepare'}));
} else {
  assert.equal(p.phase,'restore');
  const first=p.retained;
  const restored=selection(await state(first.id,'requires_action'));
  assert.deepEqual(restored,{id:first.id,turn:first.turn,call:first.call});
  const before=(await owner.sessions.turns.items.list(first.turn,{session_id:first.id,order:'asc'})).data;
  inspect(before);
  assert.equal(hash(before),first.history);
  await assert.rejects(peer.sessions.retrieve(first.id),e=>e.status===404);
  const current=await owner.sessions.update(first.id,{agent:{tools:[]}});
  assert.equal(current.id,first.id);
  const event={events:[{type:'agent.session.input.tool_result',turn_id:first.turn,call_id:first.call,
    success:true,output:JSON.stringify(p.selection)}]};
  await assert.rejects(peer.sessions.events.create(first.id,event),e=>e.status===404);
  assert.equal((await owner.sessions.events.create(first.id,event).asResponse()).status,202);
  await state(first.id,'idle');
  const terminal=await owner.sessions.turns.retrieve(first.turn,{session_id:first.id});
  assert.equal(terminal.status,'completed');
  const after=(await owner.sessions.turns.items.list(first.turn,{session_id:first.id,order:'asc'})).data;
  inspect(after);
  const calls=after.filter(i=>i.type==='function_call');
  const results=after.filter(i=>i.type==='function_call_output');
  assert.equal(calls.length,1);
  assert.equal(results.length,1);
  assert.equal(calls[0].call_id,first.call);
  assert.equal(results[0].call_id,first.call);
  assert.deepEqual(JSON.parse(results[0].output),p.selection);
  const answer=after.filter(i=>i.role==='assistant').flatMap(i=>i.content).map(i=>i.text).join('');
  assert.ok(answer.includes(p.selection.revision_label),'answer omitted the registered release');
  process.stdout.write(JSON.stringify({sdk:version,...restored,history:hash(before),phase:'restore',
    terminal:terminal.status,result_count:results.length,closed_selector:true,peer:404,
    selection:p.selection,answer,verbatim_revision:answer.trim()===p.selection.revision_label,completed_items:hash(after)}));
}
