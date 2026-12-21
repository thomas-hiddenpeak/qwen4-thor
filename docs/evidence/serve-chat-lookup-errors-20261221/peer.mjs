/** One side of a real SDK handoff. Fetch returns bytes in memory only. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const { ReleaseLookupError, ChatReleaseLookup } = await import(
  pathToFileURL(resolve('tools/examples/js/response_project_receipt.mjs')));
const dir = process.argv[2];
const { default: OpenAI } = await import(pathToFileURL(join(dir, 'index.mjs')));
const { version } = JSON.parse(readFileSync(join(dir, 'package.json')));
const { directory, settings, caps, turn, wire, requests } = JSON.parse(readFileSync(0, 'utf8'));
const methods = [];
const client = new OpenAI({ baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture',
  fetch: async (target, init) => {
    assert.equal(String(target), 'https://q4t.invalid/v1/chat/completions');
    assert.equal(init.redirect, 'error');
    assert.equal(init.method, 'POST');
    const headers = new Headers(init.headers);
    assert.equal(headers.get('x-stainless-retry-count'), '0');
    const body = JSON.parse(init.body);
    const name = (body.stream ? 'tool' : 'answer') + (body.q4t_replay_only ? '-lookup' : '-first');
    const key = headers.get('idempotency-key');
    assert.deepEqual(body, JSON.parse(requests[name].body));
    methods.push([name, key]);
    return new Response(wire[name], { headers: { 'Content-Type': requests[name].headers['content-type'] } });
  } });
const lookup = new ChatReleaseLookup(directory, client, settings);
let result;
try {
  const proof = await lookup[turn]({ capabilities: caps });
  assert.equal(turn, 'resume');
  assert.deepEqual(await lookup.resume({ capabilities: caps }), proof);
  result = proof.publication_revision;
} catch (e) {
  if (!(e instanceof ReleaseLookupError)) throw e;
  assert.ok(!e.message.includes('fixture service detail'));
  result = e.code;
}
console.log(JSON.stringify({ result, methods, version }));
