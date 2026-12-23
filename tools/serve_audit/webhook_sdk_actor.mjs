// Exercise an installed SDK and return the actual response only through the caller's pipe.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {createInterface} from 'node:readline';
import {pathToFileURL} from 'node:url';

const root = resolve(process.argv[2]);
const {name, version} = JSON.parse(readFileSync(resolve(root, 'package.json')));
assert.equal(name, 'openai');
const {default:OpenAI} = await import(pathToFileURL(resolve(root, 'index.mjs')));
const lines = createInterface({input:process.stdin, crlfDelay:Infinity})[Symbol.asyncIterator]();
const cfg = JSON.parse((await lines.next()).value);
assert.equal(version, cfg.version);
const base = new URL(cfg.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
let wire;
async function observe(input, init) {
  const req = new Request(input, init);
  const url = new URL(req.url);
  if (url.href === 'data:,' && req.method === 'GET') return fetch(req);
  assert.equal(url.origin, base.origin);
  assert.equal(wire, undefined);
  const res = await fetch(req);
  wire = {method:req.method, path:url.pathname, query:url.search.slice(1), status:res.status,
          mime:res.headers.get('content-type').split(';')[0], trace:res.headers.get('x-request-id'),
          reply:await res.clone().json()};
  return res;
}
const clients = {};
for (const tenant of ['owner','peer']) {
  clients[tenant] = new OpenAI({apiKey:cfg[tenant],baseURL:cfg.base,fetch:observe,timeout:20000,maxRetries:0});
}
const native = typeof clients.owner.webhooks.create === 'function';
const send = value => process.stdout.write(JSON.stringify(value)+'\n');
send({version,mode:native ? 'resource' : 'generic'});
let page;
for await (const line of lines) {
  const c = JSON.parse(line);
  const api = clients[c.tenant];
  const hooks = api.webhooks;
  if (c.op === 'verify') {
    const headers = new Headers(c.headers);
    const event = await hooks.unwrap(c.payload,headers,c.accepted[0]);
    for (const key of c.accepted.slice(1)) await hooks.verifySignature(c.payload,headers,key);
    for (const [text,key] of [[c.payload+' ',c.accepted[0]], ...c.revoked.map(k=>[c.payload,k])]) {
      await assert.rejects(hooks.verifySignature(text,headers,key), OpenAI.InvalidWebhookSignatureError);
    }
    send({event:event.id,resource:event.data.id,type:event.type,accepted:c.accepted.length,rejected:1+c.revoked.length});
    continue;
  }
  let result;
  wire = undefined;
  try {
    if (!native) {
      const options = c.verb === 'GET' ? {query:c.params} : c.verb === 'POST' ? {body:c.params} : {};
      result = await api[c.verb.toLowerCase()](c.path,options);
    } else {
      if (c.op === 'catalog') result = await hooks.eventTypes.list();
      else if (c.op === 'next_page') {
        assert.equal(page.hasNextPage(),true);
        result = await page.getNextPage();
      } else {
        const name = c.op === 'rotate_secret' ? 'rotateSecret' : c.op;
        result = await hooks[name](...(c.id ? [c.id] : []), c.params);
      }
      if (c.op === 'list') page = result;
      if (c.op === 'list' || c.op === 'next_page') result = {...result.body, data:result.data};
    }
  } catch (err) {
    if (!(err instanceof OpenAI.NotFoundError)) throw err;
    result = null;
  }
  assert.ok(wire?.trace);
  send({parsed:result,wire});
}
