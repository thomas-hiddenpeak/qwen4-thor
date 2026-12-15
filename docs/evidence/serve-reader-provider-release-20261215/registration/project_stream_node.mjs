import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [pkg, readerPath] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const reader = await import(pathToFileURL(readerPath));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const cases = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const calls = [];
  const sdk = new OpenAI({
    apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      const target = new URL(url);
      assert.equal(target.host, 'q4t.invalid');
      assert.equal(target.search, '');
      calls.push(init.method);
      if (init.method === 'POST') {
        assert.equal(target.pathname, '/v1/responses');
        assert.deepEqual(JSON.parse(init.body), row.request);
        if (row.resource) {
          return new Response(row.resource, { headers: { 'content-type': 'application/json' } });
        }
        return new Response(row.stream, { headers: { 'content-type': 'text/event-stream' } });
      }
      assert.equal(init.method, 'GET');
      assert.equal(target.pathname, '/v1/responses/' + row.id);
      return new Response(row.stored, { headers: { 'content-type': 'application/json' } });
    },
  });
  const cursor = new reader.ResponseStreamCursor();
  const opts = { cursor, request: row.request };
  if (row.recover) opts.retrieveStored = id => sdk.responses.retrieve(id);
  const stream = await sdk.responses.create(row.request);
  const result = { calls };
  try {
    if (row.resource) {
      const resource = reader.readResponseResource(stream, { request: row.request });
      const [parent, child] = resource.output;
      Object.assign(result, {
        id: resource.id, parent: parent.call_id, caller: child.caller.caller_id,
        child: child.call_id, tool: child.name, arguments: child.arguments,
      });
    } else {
      const terminal = await reader.readResponseTerminal(stream, opts);
      const text = terminal.output.filter(item => item.type === 'message')
        .flatMap(item => item.content).filter(item => item.type === 'output_text')
        .map(item => item.text).join('');
      Object.assign(result, {
        id: terminal.id, status: terminal.status, text, inputs: terminal.usage.input_tokens,
        outputs: terminal.usage.output_tokens, total: terminal.usage.total_tokens,
      });
    }
  } catch (err) {
    if (!(err instanceof reader.ResponseStreamProtocolError)) throw err;
  }
  cases[name] = { node: { ...result, position: cursor.sequence_number, bound: cursor.response_id } };
}
process.stdout.write(JSON.stringify({ version, cases }));
