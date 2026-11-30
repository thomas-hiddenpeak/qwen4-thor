// Capture an Agent event subscription or an initial background Responses prefix.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { pathToFileURL } from 'node:url';

const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
const cfg = JSON.parse((await lines[Symbol.asyncIterator]().next()).value);
lines.close();
const root = resolve(process.argv[2]);
const { name, version } = JSON.parse(readFileSync(resolve(root, 'package.json')));
assert.equal(name, 'openai');
assert.equal(cfg.version, version);
const { default: OpenAI } = await import(pathToFileURL(resolve(root, 'index.mjs')));
const base = new URL(cfg.base);
assert.deepEqual([base.protocol, base.hostname, base.pathname], ['https:', '127.0.0.1', '/v1']);
const path = cfg.response_prefix ? '/responses' : '/agents/sessions/' + cfg.session + '/events';
const stopEvent = cfg.response_prefix ? 'response.output_text.delta' : 'agent.session.idle';
const chunks = [];
let byteCount = 0;
let wire;
async function capture(input, init) {
  const request = new Request(input, init);
  const url = new URL(request.url);
  if (url.href === 'data:,' && request.method === 'GET') return fetch(request);
  assert.equal(url.origin, base.origin);
  assert.equal(url.pathname, '/v1' + path);
  assert.equal(request.headers.get('authorization'), 'Bearer ' + cfg.owner);
  const text = request.body ? await request.clone().text() : '';
  const body = text ? JSON.parse(text) : null;
  assert.deepEqual(body, cfg.response_prefix ? cfg.request : null);
  assert.equal(wire, undefined);
  const response = await fetch(request, { redirect: 'error' });
  wire = { method: request.method, path: url.pathname, query: url.search.slice(1),
    beta: request.headers.get('openai-beta'), accept: request.headers.get('accept'), role: 'owner',
    body, status: response.status, trace: response.headers.get('x-request-id'),
    mime: response.headers.get('content-type').split(';')[0] };
  if (cfg.response_prefix) wire.request_body_bytes = Buffer.byteLength(text);
  assert.equal(wire.status, 200);
  assert.equal(wire.mime, 'text/event-stream');
  const stream = response.body.pipeThrough(new TransformStream({
    transform(chunk, controller) {
      byteCount += chunk.byteLength;
      assert.ok(byteCount <= (1 << 20));
      chunks.push(Buffer.from(chunk));
      controller.enqueue(chunk);
    },
  }));
  return new Response(stream, { status: response.status, headers: response.headers });
}
const api = new OpenAI({ apiKey: cfg.owner, baseURL: cfg.base, timeout: 30000, maxRetries: 0, fetch: capture });
let stream;
if (cfg.response_prefix) {
  const resource = cfg.beta ? api.beta.responses : api.responses;
  stream = resource ? await resource.create(cfg.request) :
    await api.post('/responses?beta=true', { body: cfg.request, stream: true });
  wire.accessor = resource ? 'resource' : 'generic';
} else {
  stream = api.beta.agents ? await api.beta.agents.sessions.events.stream(cfg.session) :
    await api.get(path, { stream: true, headers: { 'OpenAI-Beta': 'agents=v1', Accept: 'text/event-stream' } });
}
assert.ok(wire.trace);
process.stdout.write(JSON.stringify({ listening: wire.trace }) + '\n');
const events = [];
try {
  for await (const event of stream) {
    events.push(event);
    assert.ok(events.length <= 256);
    if (event.type === stopEvent) break;
  }
} finally {
  stream.controller.abort();
}
assert.equal(events.at(-1)?.type, stopEvent);
wire.sse_base64 = Buffer.concat(chunks).toString('base64');
process.stdout.write(JSON.stringify({ wire, parsed: events }) + '\n');
