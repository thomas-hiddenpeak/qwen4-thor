import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../../../tools/serve_protocol/sdk.mjs';
import {appendFinal, appendToolErrors, appendToolResults, makeRequest,
  parseCompletion} from '../../../tools/examples/js/chat_client.mjs';

const spec = JSON.parse(readFileSync(0, 'utf8'));
const {OpenAI, version} = loadSdk(process.argv[2], process.argv[3]);
let response = spec.replies.refusal.reply;
const wire = [];
const client = new OpenAI({
  apiKey: 'fixture', baseURL: 'https://fixture.invalid/v1', maxRetries: 0,
  fetch: async (input, init) => {
    if (String(input).startsWith('data:')) return fetch(input, init);
    const req = new Request(input, init);
    assert.equal(req.method, 'POST');
    assert.equal(req.url, 'https://fixture.invalid/v1/chat/completions');
    wire.push(await req.json());
    return Response.json(response);
  }
});
const create = body => client.chat.completions.create(body);
for (const body of Object.values(spec.inputs)) await create(body);
for (const [name, row] of Object.entries(spec.replies)) {
  response = row.reply;
  const source = await create(spec.seed);
  assert.deepEqual(source, response);
  const turn = parseCompletion(source, {preserveToolArguments: name === 'bad-args'});
  const history = structuredClone(spec.seed.messages);
  if (name === 'bad-args') assert.throws(() => appendToolResults([], turn, row.results));
  const append = name === 'bad-args' ? appendToolErrors :
    row.results ? appendToolResults : appendFinal;
  const messages = append(history, turn, row.results);
  if (name === 'audio') {
    const original = [...history, source.choices[0].message];
    const snapshot = structuredClone(original);
    assert.deepEqual(makeRequest(original).messages.at(-1).audio, messages.at(-1).audio);
    assert.deepEqual(original, snapshot);
  }
  assert.deepEqual(source, response);
  assert.deepEqual(history, spec.seed.messages);
  await create({model: response.model, messages});
}
console.log(JSON.stringify({tag: 'node-' + version, wire}));
