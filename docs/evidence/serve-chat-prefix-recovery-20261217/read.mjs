import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const [folder, sdk, label] = process.argv.slice(2);
const { ChatClient, ProtocolError } = await import(pathToFileURL(resolve(folder, 'tools/examples/js/chat_client.mjs')));
const { default: OpenAI } = await import(pathToFileURL(resolve(sdk, 'index.mjs')));
assert.equal('node-' + JSON.parse(readFileSync(resolve(sdk, 'package.json'))).version, label);
const data = JSON.parse(readFileSync(0, 'utf8'));
const rows = [];
for (const row of data.rows) {
  const sent = [];
  const client = new ChatClient(OpenAI, { model:row.original.model, baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture',
    fetchImpl: async (url, init) => {
      assert.equal(String(url), 'https://q4t.invalid' + row.path);
      assert.equal(init.method, row.method);
      assert.equal(new Headers(init.headers).get('authorization'), 'Bearer fixture');
      assert.equal(new Headers(init.headers).get('idempotency-key'), row.key);
      assert.deepEqual(init.body ? JSON.parse(init.body) : null, row.sent);
      sent.push(row.method);
      return new Response(row.raw, { status: row.status, headers: { 'Content-Type': row.media } });
    } });
  const receivedSse = Buffer.concat([Buffer.from(row.prior),
    row.name.endsWith('cut-utf8') ? Buffer.of(0xe4, 0xb8) : Buffer.alloc(0)]);
  const body = structuredClone(row.original);
  let outcome;
  try {
    const result = row.method === 'GET' ? await client.storedCompletion(row.id, body, { receivedSse })
      : await client.recoverStoredCompletion(body, { key: row.key, capabilities: JSON.parse(data.caps), receivedSse });
    if (row.format) {
      assert.equal(result.id, row.id);
      outcome = 'match';
    } else if (result.finish_reason === 'tool_calls') {
      assert.equal(result.message.tool_calls.length, 1);
      const [tool] = result.message.tool_calls;
      assert.deepEqual(tool.function, { name: 'read_release_record', arguments: '{}' });
      outcome = tool.id;
    } else outcome = result.message.content;
  } catch (error) {
    if (error instanceof ProtocolError) outcome = 'invalid';
    else if (error.status === 409 && error.code === 'stored_write_outcome_unknown') outcome = 'unknown';
    else throw error;
  }
  assert.deepEqual(body, row.original);
  rows.push({ name: row.name, sent, outcome });
}
console.log(JSON.stringify(rows));
