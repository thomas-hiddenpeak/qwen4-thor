// Consume and independently record the installed Node SDK's Beta Responses stream.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const cfg = JSON.parse(readFileSync(0, 'utf8'));
const sdk = resolve(process.argv[2]);
const pkg = JSON.parse(readFileSync(resolve(sdk, 'package.json')));
assert.equal(pkg.name, 'openai');
assert.equal(cfg.sdk, 'node-' + pkg.version);
const {default: OpenAI} = await import(pathToFileURL(resolve(sdk, 'index.mjs')));
const base = new URL(cfg.base);
assert.deepEqual([base.protocol, base.hostname, base.pathname], ['https:', '127.0.0.1', '/v1']);
const rows = [];

function client(key, role) {
  async function capture(input, init) {
    const req = new Request(input, init);
    if (req.url === 'data:,' && req.method === 'GET') return fetch(req);
    const url = new URL(req.url);
    assert.equal(url.origin, base.origin);
    assert.equal(req.headers.get('authorization'), 'Bearer ' + key);
    assert.ok(rows.length < 3);
    const text = req.body ? await req.clone().text() : '';
    const res = await fetch(req, {redirect: 'error'});
    const chunks = [];
    let size = 0;
    const body = res.body.pipeThrough(new TransformStream({
      transform(chunk, controller) {
        size += chunk.byteLength;
        assert.ok(size <= 1 << 20);
        chunks.push(Buffer.from(chunk));
        controller.enqueue(chunk);
      },
    }));
    rows.push({method: req.method, path: url.pathname, query: url.search.slice(1), role,
      body: text ? JSON.parse(text) : null, lang: req.headers.get('x-stainless-lang'),
      version: req.headers.get('x-stainless-package-version'), trace: res.headers.get('x-request-id'),
      status: res.status, mime: res.headers.get('content-type').split(';')[0], chunks});
    return new Response(body, {status: res.status, headers: res.headers});
  }
  return new OpenAI({apiKey: key, baseURL: cfg.base, maxRetries: 0, timeout: 60000, fetch: capture});
}

async function consume(stream) {
  const events = [];
  for await (const event of await stream) {
    assert.ok(events.length < 256);
    events.push(event);
  }
  return events;
}

const owner = client(cfg.owner, 'owner'), peer = client(cfg.peer, 'peer');
const named = Boolean(owner.beta.responses);
const created = await consume(named ? owner.beta.responses.create(cfg.request) :
  owner.post('/responses?beta=true', {body: cfg.request, stream: true}));
assert.equal(created.at(-1)?.type, 'response.completed');
const id = created.at(-1).response.id;
let replay = null, error = null;
if (cfg.retrieve) {
  const get = api => named ? api.beta.responses.retrieve(id, {stream: true}) :
    api.get('/responses/' + id + '?beta=true&stream=true', {stream: true});
  replay = await consume(get(owner));
  await assert.rejects(consume(get(peer)), exc => {
    error = {kind: exc.constructor.name, status: exc.status, code: exc.code};
    return exc instanceof OpenAI.NotFoundError && exc.status === 404;
  });
}
const requests = rows.map(({chunks, ...row}) => ({...row, wire: Buffer.concat(chunks).toString('base64')}));
console.log(JSON.stringify({sdk: cfg.sdk, named, created, replay, error, requests}));
