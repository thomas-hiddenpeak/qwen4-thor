/** One side of a real SDK handoff. Fetch returns bytes in memory only. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const { ReleaseLookupError, ResponsesReleaseLookup } = await import(
  pathToFileURL(resolve('tools/examples/js/response_project_receipt.mjs')));
const dir = process.argv[2];
const { default: OpenAI } = await import(pathToFileURL(join(dir, 'index.mjs')));
const { version } = JSON.parse(readFileSync(join(dir, 'package.json')));
const { directory, settings, caps, call, answer, events, turn } = JSON.parse(readFileSync(0, 'utf8'));
const methods = [];
const client = new OpenAI({ baseURL: 'https://q4t.invalid/v1', apiKey: 'sample-credential',
  fetch: async (target, init) => {
    const url = new URL(target);
    assert.equal(url.origin, 'https://q4t.invalid');
    assert.equal(url.search, settings.beta ? '?beta=true' : '');
    assert.equal(init.redirect, 'error');
    const headers = new Headers(init.headers);
    assert.equal(headers.get('x-stainless-retry-count'), '0');
    if (init.method === 'GET') {
      assert.equal(turn, 'resume');
      assert.equal(url.pathname, '/v1/responses/' + answer.id);
      methods.push('get');
      return Response.json(answer);
    }
    assert.equal(turn, 'start');
    assert.equal(init.method, 'POST');
    assert.equal(url.pathname, '/v1/responses');
    const body = JSON.parse(init.body);
    const { metadata } = body;
    assert.equal(headers.get('idempotency-key'), metadata.job + '-' + metadata.turn);
    assert.equal(body.q4t_replay_only, undefined);
    methods.push(metadata.turn);
    if (!body.stream) return Response.json({ ...call, metadata });
    assert.equal(body.input[0].call_id, call.output[0].call_id);
    if (settings.structured) assert.deepEqual(body.text.format.schema, body.tools[0].output_schema);
    for (const event of events) if (event.response) event.response.metadata = metadata;
    const wire = events.map(e => 'data: ' + JSON.stringify(e) + '\n\n').join('');
    return new Response(wire, { headers: { 'content-type': 'text/event-stream' } });
  } });
const lookup = new ResponsesReleaseLookup(directory, client, settings);
let result;
try {
  const proof = await lookup[turn]({ capabilities: caps });
  assert.equal(turn, 'resume');
  assert.deepEqual(await lookup.resume({ capabilities: caps }), proof);
  result = proof.publication_revision;
} catch (e) {
  if (!(e instanceof ReleaseLookupError)) throw e;
  result = e.code;
}
console.log(JSON.stringify({ result, methods, version }));
