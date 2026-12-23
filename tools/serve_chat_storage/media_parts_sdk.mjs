// Exercise the SDK's own cursor and error handling on a stored Chat.
import assert from 'node:assert/strict';
import {mkdirSync, readFileSync, statSync, writeFileSync} from 'node:fs';
import {networkInterfaces} from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';

const config = JSON.parse(readFileSync(0, 'utf8'));
const require = createRequire(import.meta.url);
const OpenAI = require(process.argv[2]).default;
const version = JSON.parse(readFileSync(path.join(process.argv[2], 'package.json'))).version;
assert.equal(version, config.version);
const base = new URL(config.base);
assert.equal(base.hostname, '127.0.0.1');
assert.equal(base.pathname, '/v1');
if (base.protocol !== 'https:') {
  assert.equal(base.protocol, 'http:');
  assert.ok(config.parent_netns > 0);
  assert.notEqual(statSync('/proc/self/ns/net').ino, config.parent_netns);
  assert.deepEqual(Object.keys(networkInterfaces()), ['lo']);
}
mkdirSync(config.capture, {mode: 0o700});
const requests = [];
function client(role) {
  return new OpenAI({apiKey: config[role], baseURL: config.base, maxRetries: 0, timeout: 30000,
    fetch: async (input, init) => {
      const request = new Request(input, init);
      const url = new URL(request.url);
      assert.equal(url.origin, base.origin);
      assert.equal(request.headers.get('authorization'), 'Bearer ' + config[role]);
      const number = requests.length + 1;
      assert.ok(number <= 3);
      const record = path.join(config.capture, String(number));
      writeFileSync(record + '.request', Buffer.from(await request.clone().arrayBuffer()));
      const response = await fetch(request);
      writeFileSync(record + '.wire', Buffer.from(await response.clone().arrayBuffer()));
      requests.push({method: request.method, path: url.pathname, query: url.search.slice(1), role,
        version: request.headers.get('x-stainless-package-version'), status: response.status,
        id: response.headers.get('x-request-id')});
      return response;
    }});
}

assert.equal(config.action, 'read');
const owner = client('owner');
const page = await owner.chat.completions.messages.list(config.chat_id, {order: 'asc', limit: 2});
assert.ok(page.hasNextPage());
const last = await page.getNextPage();
assert.equal(last.body.has_more, false);
const rows = [...page.data, ...last.data];
const wire = [1, 2].flatMap(i =>
  JSON.parse(readFileSync(path.join(config.capture, i + '.wire'), 'utf8')).data);
let denial;
await assert.rejects(client('peer').chat.completions.messages.list(config.chat_id), error => {
  denial = error.code;
  return error instanceof OpenAI.NotFoundError && error.status === 404;
});
console.log(JSON.stringify({chat_id: config.chat_id, sdk: 'node-' + version, denial, requests,
  ids: rows.map(row => row.id), roles: rows.map(row => row.role),
  parsed_parts_equal_wire: rows.every((row, i) =>
    JSON.stringify(row.content_parts) === JSON.stringify(wire[i].content_parts)),
  kinds: rows.map(row => row.content_parts?.map(part => part.type) ?? null)}));
