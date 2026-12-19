import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';
import { singleWriteClient } from '../../../tools/serve_responses/write_client.mjs';

const cfg = JSON.parse(readFileSync(0, 'utf8'));
const { tag, prior, spec } = cfg;
const { OpenAI, version } = loadSdk(process.argv[2], tag.slice(5));
assert.equal(tag, 'node-' + version);
const events = [];
const client = new OpenAI({
  baseURL: cfg.url, apiKey: cfg.owner, maxRetries: 2, timeout: 6000,
  fetch: async (input, init) => {
    if (String(input).startsWith('data:')) return fetch(input, init);
    assert.ok(events.length < (prior ? 2 : 4));
    const req = new Request(input, init);
    const { pathname: path, search } = new URL(req.url);
    const row = { method: req.method, path, query: search.slice(1),
      retry: req.headers.get('X-Stainless-Retry-Count'),
      key: req.headers.get('Idempotency-Key'),
      body: path.endsWith('/uploads') ? await req.clone().json() : null };
    events.push(row);
    const response = await fetch(req);
    row.status = response.status;
    if (path.endsWith('/cancel')) {
      assert.equal(response.status, 200);
      assert.equal(response.bodyUsed, false);
      await response.body.cancel();
      row.dropped = true;
      throw new Error('Lost cancellation response');
    }
    row.result = await response.clone().json();
    return response;
  },
});
function opts(name, lookup = false) {
  return { headers: { 'Idempotency-Key': tag + '-' + name },
    query: lookup ? { q4t_replay_only: 'true' } : {} };
}
const uploads = () => singleWriteClient(client).uploads;
const payload = () => ({ data: new File(['abc'], 'blob') });
let id = prior;
if (!prior) {
  id = (await uploads().create(spec, opts('create'))).id;
  const part = await uploads().parts.create(id, payload(), opts('part'));
  assert.equal(part.upload_id, id);
  await assert.rejects(uploads().cancel(id), err => err instanceof OpenAI.APIConnectionError);
  assert.equal(events.at(-1).dropped, true);
}
const current = await uploads().create(spec, opts('create', true));
assert.equal(current.id, id);
assert.equal(current.status, 'cancelled');
assert.ok(current.file == null);
if (prior) {
  await assert.rejects(uploads().parts.create(id, payload(), opts('part', true)),
    err => err.status === 409 && err.code === 'upload_not_pending');
}
console.log(JSON.stringify({ tag, id, events }));
