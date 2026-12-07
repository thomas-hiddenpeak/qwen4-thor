// Usage: node read_thread.mjs 7.47.0 /path/to/openai [evidence-directory]
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {dirname, join, resolve} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {gunzipSync} from 'node:zlib';

const [version, library, evidence = dirname(fileURLToPath(import.meta.url))] =
  process.argv.slice(2);
const readJSON = path => JSON.parse(readFileSync(path, 'utf8'));
assert.equal(readJSON(join(library, 'package.json')).version, version);
const {default: OpenAI} = await import(pathToFileURL(resolve(library, 'index.mjs')).href);
const proof = readJSON(join(evidence, 'candidate-managed.json'));
const wire = readFileSync(join(evidence, 'candidate-switch-wire.json.gz'));
assert.equal(createHash('sha256').update(wire).digest('hex'), proof.wire_sha256);

const records = JSON.parse(gunzipSync(wire));
const rows = [...records.primary, ...records.fallback]
  .filter(row => row.path.includes('/chatkit/threads/'));
const observed = [];
async function fetchRecorded(input, init) {
  const request = new Request(input, init);
  const row = rows[observed.length];
  const url = new URL(request.url);
  assert.equal(request.method, 'GET');
  assert.equal(url.pathname, row.path);
  assert.equal(request.headers.get('authorization'),
    'Bearer ' + (row.status === 404 ? 'peer' : 'owner'));
  assert.deepEqual([...url.searchParams], row.path.endsWith('/items') ? [['order', 'asc']] : []);
  observed.push(row.id);
  return new Response(row.body, {status: row.status,
    headers: {'content-type': 'application/json', 'x-request-id': row.id}});
}

const threads = apiKey => new OpenAI({
  apiKey, baseURL: 'https://example.invalid/v1', maxRetries: 0, fetch: fetchRecorded,
}).beta.chatkit.threads;
const owner = threads('owner');
const peer = threads('peer');
const {thread, ids} = proof.receipt;
const pages = [ids, proof.fallback.final_ids];
const counts = {locked_threads: 0, item_pages: 0, foreign_404: 0};
for (const row of rows) {
  const body = JSON.parse(row.body);
  if (row.status === 404) {
    await assert.rejects(peer.retrieve(thread), error =>
      error.status === 404 && error.code === body.error.code && error.code === 'object_not_found');
    counts.foreign_404++;
  } else if (row.path.endsWith('/items')) {
    const page = await owner.listItems(thread, {order: 'asc'});
    assert.deepEqual(page.data, body.data);
    assert.equal(page.has_more, false);
    assert.deepEqual(page.data.map(item => item.id), pages[counts.item_pages]);
    counts.item_pages++;
  } else {
    const obj = await owner.retrieve(thread);
    assert.deepEqual(obj, body);
    assert.deepEqual(obj.status, {type: 'locked', reason: 'Review required'});
    assert.equal(obj.id, thread);
    counts.locked_threads++;
  }
}
assert.equal(new Set(observed).size, 5);
assert.equal(observed.length, rows.length);
assert.deepEqual(counts, {locked_threads: 2, item_pages: 2, foreign_404: 1});
console.log(JSON.stringify({sdk: 'node-' + version, source_sha256: proof.wire_sha256,
  replies: observed.length, ...counts}));
