import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const p = JSON.parse(readFileSync(0, 'utf8'));
const { default: OpenAI } = await import(pathToFileURL(resolve(p.sdk, 'index.mjs')));
const sdk = new OpenAI({ baseURL: p.base, apiKey: process.env.Q4T_SHELL_TEST_KEY, maxRetries: 0, timeout: 35000 });
let count = 0, terminal;
for await (const event of await sdk.responses.retrieve(p.id, {
  stream: true, include: ['code_interpreter_call.outputs'], include_obfuscation: false
})) {
  assert.equal(event.sequence_number, count++);
  if (event.type === 'response.completed') terminal = event.response;
}
assert.equal(terminal.id, p.id);
const policy = terminal.tools[0].container.network_policy;
assert.deepEqual(policy, {type: 'allowlist', allowed_domains: ['release.test']});
const call = terminal.output.find(item => item.type === 'code_interpreter_call');
const msg = terminal.output.find(item => item.type === 'message');
assert.equal(call.status, 'completed');
const answer = msg.content[0].text.trim();
assert.equal(call.outputs[0].logs.trim(), answer);
const version = JSON.parse(readFileSync(resolve(p.sdk, 'package.json'))).version;
console.log(JSON.stringify({ id: terminal.id, version, count, call_id: call.id, container: call.container_id, answer }));
