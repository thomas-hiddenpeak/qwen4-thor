// Execute the management side of the same ChatKit scenario on a stock Node SDK.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {createInterface} from 'node:readline';
import {pathToFileURL} from 'node:url';

const root = resolve(process.argv[2]);
const {name, version} = JSON.parse(readFileSync(resolve(root, 'package.json')));
assert.equal(name, 'openai');
const {default: OpenAI} = await import(pathToFileURL(resolve(root, 'index.mjs')));
const lines = createInterface({input: process.stdin, crlfDelay: Infinity})[Symbol.asyncIterator]();
const cfg = JSON.parse((await lines.next()).value);
assert.equal(version, cfg.version);
const base = new URL(cfg.base);
assert.deepEqual([base.protocol, base.hostname, base.pathname], ['https:', '127.0.0.1', '/v1']);
let wire;
async function observe(input, init) {
  const req = new Request(input, init);
  const url = new URL(req.url);
  if (url.href === 'data:,' && req.method === 'GET') return fetch(req);
  assert.equal(url.origin, base.origin);
  assert.equal(wire, undefined);
  const res = await fetch(req);
  wire = {method: req.method, path: url.pathname, query: url.search.slice(1), status: res.status,
          trace: res.headers.get('x-request-id'), mime: res.headers.get('content-type').split(';')[0],
          reply: await res.clone().json()};
  return res;
}
const clients = {};
for (const role of ['owner', 'peer']) {
  clients[role] = new OpenAI({apiKey: cfg[role], baseURL: cfg.base, fetch: observe,
                             timeout: 45000, maxRetries: 0}).beta.chatkit;
}
const send = value => process.stdout.write(JSON.stringify(value) + '\n');
send({version});
let page;
for await (const line of lines) {
  const {role, op, args, params} = JSON.parse(line);
  const [resource, name] = op.split('.');
  const api = clients[role][resource];
  let parsed;
  wire = undefined;
  try {
    let result;
    if (name === 'next_page') {
      assert.equal(page.hasNextPage(), true);
      page = result = await page.getNextPage();
    } else {
      const method = name === 'list_items' ? 'listItems' : name;
      result = await api[method](...args, params);
      if (name === 'list_items') page = result;
    }
    parsed = ['list', 'list_items', 'next_page'].includes(name) ? {...result.body, data: result.data} : result;
  } catch (err) {
    if (!(err instanceof OpenAI.NotFoundError)) throw err;
    parsed = null;
  }
  assert.ok(wire?.trace);
  send({parsed, wire});
}
