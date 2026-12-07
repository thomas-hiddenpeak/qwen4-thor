// Read the same management responses with an installed official Node client.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {join, resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {gunzipSync} from 'node:zlib';

const [version, library, directory, prefix] = process.argv.slice(2);
assert.equal(JSON.parse(readFileSync(join(library, 'package.json'))).version, version);
const {default: OpenAI} = await import(pathToFileURL(resolve(library, 'index.mjs')).href);
const receipt = JSON.parse(readFileSync(join(directory, prefix + 'business.json')));
const archive = readFileSync(join(directory, prefix + 'wire.json.gz'));
const digest = createHash('sha256').update(archive).digest('hex');
assert.equal(digest, receipt.wire_gzip_sha256);
const profiles = {};
for (const [role, records] of Object.entries(JSON.parse(gunzipSync(archive)))) {
  const source = receipt.profiles[role];
  const rows = records.filter(r => r.path.startsWith('/v1/chatkit/threads'));
  const ids = [];
  const outcomes = {};
  async function respond(input, init) {
    const request = new Request(input, init);
    const url = new URL(request.url);
    const row = rows[ids.length];
    assert.equal(request.method, 'GET');
    assert.equal(url.hostname, 'example.invalid');
    assert.equal(url.pathname, row.path);
    assert.deepEqual([...url.searchParams], [...new URLSearchParams(row.query)]);
    assert.equal(request.headers.get('authorization'),
      'Bearer ' + (row.action === 'peer.get_foreign' ? 'peer' : 'owner'));
    ids.push(row.trace);
    return new Response(row.body, {status: row.status,
      headers: {'content-type': 'application/json', 'x-request-id': row.trace}});
  }
  const client = key => new OpenAI({apiKey: key, baseURL: 'https://example.invalid/v1',
    maxRetries: 0, fetch: respond}).beta.chatkit.threads;
  const owner = client('owner'), peer = client('peer');
  for (const row of rows) {
    const body = JSON.parse(row.body);
    let call;
    if (row.action === 'peer.get_foreign') call = () => peer.retrieve(source.thread);
    else if (row.path.endsWith('/items')) call = () => owner.listItems(source.thread, {order: 'asc'});
    else call = () => owner.list(Object.fromEntries(new URLSearchParams(row.query)));
    if (row.status === 200) {
      const page = await call();
      assert.equal(page.has_more, false);
      assert.deepEqual(page.data, body.data);
      const expected = {'management.list_reader': [source.thread],
        'reader.original_items': source.original_item_ids, 'reader.current_items': source.final_item_ids};
      assert.deepEqual(page.data.map(item => item.id), expected[row.action]);
    } else {
      const code = row.status === 404 ? 'object_not_found' : 'chatkit_thread_invalid';
      assert.ok([404, 503].includes(row.status));
      assert.equal(body.error.code, code);
      await assert.rejects(call(), error => error.status === row.status &&
        error.code === code && error.headers.get('x-request-id') === row.trace);
    }
    outcomes[row.status] = (outcomes[row.status] ?? 0) + 1;
  }
  assert.equal(ids.length, 6);
  assert.equal(new Set(ids).size, 6);
  assert.deepEqual(outcomes, {200: 3, 404: 1, 503: 2});
  profiles[role] = {requests: ids.length, outcomes};
}
console.log(JSON.stringify({sdk: 'node-' + version, wire_sha256: digest, profiles}));
