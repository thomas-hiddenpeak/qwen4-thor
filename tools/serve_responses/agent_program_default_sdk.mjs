// Exercise the shipping configuration with only a caller-provided function.
import assert from 'node:assert/strict';
import {loadSdk} from '../serve_protocol/sdk.mjs';
import {finishProgramStream} from './agent_program_stream.mjs';

let input = '';
for await (const chunk of process.stdin) {
  input += chunk;
  assert.ok(Buffer.byteLength(input) <= 16384);
}
const p = JSON.parse(input);
const origin = new URL(p.base);
assert.equal(origin.protocol, 'https:');
assert.equal(origin.hostname, '127.0.0.1');
assert.ok(Number.isSafeInteger(p.revision) && p.revision > 0);
const selected = {path: p.path, revision: p.revision, citation: 'rev' + p.revision};
const {OpenAI, version} = loadSdk(p.sdk);
assert.equal(version, '7.47.0');
const client = apiKey => new OpenAI({baseURL: p.base, apiKey, maxRetries: 0, timeout: 90000});
const owner = client(p.key), peer = client(p.peer);
const agents = owner.beta.agents;
const code = 'const r=await tools.select_project_record({}); text(r.citation);';
const instructions = 'Use q4t_builtin_program with the supplied JavaScript to read the selected publication. ' +
  'Then answer with only the exact citation returned by the program.';
const created = await agents.create({model: 'qwen3.8-flash-next',
  instructions, reasoning: {effort: 'none'}, tools: [{type: 'programmatic_tool_calling'},
    {type: 'function', name: 'select_project_record', description: 'Get the selected local release record.',
      parameters: {type: 'object', properties: {}, additionalProperties: false, required: []}}]});
function visible(item) {
  assert.ok(!['program','program_output'].includes(item.type) && !item.type.startsWith('mcp_'));
  assert.ok(!Object.hasOwn(item,'caller') && !Object.hasOwn(item,'fingerprint'));
}
const stream = await agents.sessions.create({agent_id: created.id, environment: {type: 'none'},
  input: 'Run exactly this JavaScript in one program call: ' + code + ' Return its citation.', stream: true});
let lookupClosed = false;
async function* selectionEvents() {
  for await (const event of stream) {
    if (p.single_use && event.type === 'agent.session.requires_action') {
      assert.ok(!lookupClosed && event.session.required_actions.length === 1);
      assert.equal(event.session.required_actions[0].name, 'select_project_record');
      const current = await agents.sessions.update(event.session.id, {agent: {tools: []}});
      assert.equal(current.id, event.session.id);
      lookupClosed = true;
    }
    yield event;
  }
}
const {id,action,completedTurn,lastEvent,eventCount,eventDigest} = await finishProgramStream(
  selectionEvents(), agents.sessions, peer.beta.agents.sessions, selected, visible);
assert.equal(lookupClosed, Boolean(p.single_use));
const turn = await agents.sessions.turns.retrieve(action.turn_id, {session_id: id});
assert.equal(turn.status, 'completed');
const items = (await agents.sessions.turns.items.list(action.turn_id,{session_id:id,order:'asc'})).data;
items.forEach(visible);
const callbacks = items.filter(i => i.type === 'function_call_output');
assert.equal(callbacks.length, 1);
assert.equal(callbacks[0].call_id, action.call_id);
assert.deepEqual(JSON.parse(callbacks[0].output), selected);
const answer = items.filter(i => i.role === 'assistant').flatMap(i => i.content).map(i => i.text).join('');
assert.ok(answer.includes(selected.citation), 'answer omitted actual release citation');
process.stdout.write(JSON.stringify({sdk:version,source:selected,session:id,turn:completedTurn,
  stream_terminal:lastEvent,events:eventCount,event_sha256:eventDigest,callback:action.call_id,
  callback_count:callbacks.length,lookup_closed:lookupClosed,terminal:turn.status,answer}));
