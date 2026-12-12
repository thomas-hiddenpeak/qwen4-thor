import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const p = JSON.parse(readFileSync(0, 'utf8'));
const { default: OpenAI } = await import(pathToFileURL(resolve(p.sdk, 'index.mjs')));
const sdk = new OpenAI({ baseURL: p.base, apiKey: process.env.Q4T_SHELL_TEST_KEY, maxRetries: 0, timeout: 35000 });
let count = 0;
let terminal;
for await (const event of await sdk.responses.retrieve(p.id, {
  stream: true, include: ['code_interpreter_call.outputs'], include_obfuscation: false
})) {
  assert.equal(event.sequence_number, count++);
  if (event.type === 'response.completed') terminal = event.response;
}
assert.equal(terminal.id, p.id);
const tool = terminal.tools.find(item => item.type === 'code_interpreter');
assert.deepEqual(tool.allowed_callers, ['programmatic']);
assert.deepEqual(tool.container.network_policy, { type: 'allowlist', allowed_domains: ['release.test'] });
assert.equal(terminal.text.format.strict, true);
const child = terminal.output.find(item => item.type === 'code_interpreter_call');
const program = terminal.output.find(item => item.type === 'program');
const result = terminal.output.find(item => item.type === 'program_output');
const msg = terminal.output.find(item => item.type === 'message');
assert.equal(child.status, 'completed');
assert.equal(program.call_id, result.call_id);
const answer = JSON.parse(msg.content[0].text);
assert.deepEqual(answer, JSON.parse(child.outputs[0].logs));
assert.deepEqual(answer, JSON.parse(result.result));
const version = JSON.parse(readFileSync(resolve(p.sdk, 'package.json'))).version;
console.log(JSON.stringify({ id: terminal.id, version, count, call_id: child.id, container: child.container_id,
  parent: program.call_id, answer }));
