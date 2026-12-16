import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [pkg, path] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const reader = await import(pathToFileURL(resolve(path, 'stream_client.mjs')));
const version = JSON.parse(readFileSync(resolve(pkg, 'package.json'))).version;
const cases = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const calls = [];
  const client = new OpenAI({
    apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      const target = new URL(url);
      assert.equal(target.host, 'q4t.invalid');
      const idx = calls.length;
      calls.push(init.method);
      if (idx === 0) {
        assert.equal(init.method, 'POST');
        assert.equal(target.pathname, '/v1/responses');
        assert.equal(target.search, '');
        assert.deepEqual(JSON.parse(init.body), row.request);
        assert.ok(!init.body.includes('private-catalog-marker'));
      } else {
        assert.equal(init.method, 'GET');
        assert.equal(target.pathname, '/v1/responses/' + row.id);
        if (idx === 1) assert.equal(target.search, '');
        else assert.deepEqual(Object.fromEntries(target.searchParams),
          { stream: 'true', include_obfuscation: 'false', starting_after: String(row.position) });
      }
      const [status, data] = row.steps[idx];
      return new Response(data, { status, headers: {
        'content-type': idx !== 1 ? 'text/event-stream' : 'application/json',
      } });
    },
  });
  const cursor = new reader.ResponseStreamCursor();
  const failures = [];
  for (let i = 0; i < 3; i++) {
    try {
      const events = i === 0 ? await client.responses.create(row.request)
        : await client.responses.retrieve(cursor.response_id, {
          stream: true, starting_after: cursor.sequence_number, include_obfuscation: false,
        });
      const reply = await reader.readResponseTerminal(events, {
        cursor, request: row.request, toolHistory: row.history,
        ...(i === 0 ? { retrieveStored: id => client.responses.retrieve(id) } : {}),
      });
      assert.equal(i, 2);
      const selected = reader.responseClientCalls(reply, { request: row.request, toolHistory: row.history });
      assert.deepEqual(calls, ['POST', 'GET', 'GET', 'GET']);
      assert.equal(reply.prompt.version, row.version);
      assert.equal(cursor.sequence_number, row.last);
      assert.deepEqual(selected.map(c => c.name), row.tools);
      assert.deepEqual(failures.map(v => v.position), [row.position, row.position]);
      cases[name] = { node: { calls, failures, id: reply.id, position: cursor.sequence_number,
        tools: selected.map(c => c.name), version: reply.prompt.version, status: reply.status } };
    } catch (exc) {
      assert.ok(i < 2, exc);
      assert.ok(exc instanceof reader.ResponseStreamProtocolError && exc.message.startsWith(row.reason), exc);
      const result = { id: cursor.response_id, position: cursor.sequence_number,
        saw_output: cursor.saw_output, exception: exc.constructor.name };
      if (exc instanceof OpenAI.APIError) {
        Object.assign(result, { status: exc.status, code: exc.code, body: { error: exc.error } });
      } else assert.ok(exc instanceof reader.ResponseStreamProtocolError, exc);
      failures.push(result);
    }
  }
}
process.stdout.write(JSON.stringify({ version, cases }));
