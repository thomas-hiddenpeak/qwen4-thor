// Drive the installed Node SDK through its native vector store and file resources.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {createInterface} from 'node:readline';
import {pathToFileURL} from 'node:url';

const root = resolve(process.argv[2]);
const {version, name} = JSON.parse(readFileSync(resolve(root, 'package.json')));
const {default: OpenAI, toFile} = await import(pathToFileURL(resolve(root, 'index.mjs')));
const lines = createInterface({input: process.stdin, crlfDelay: Infinity})[Symbol.asyncIterator]();
const cfg = JSON.parse((await lines.next()).value);
const base = new URL(cfg.base);
assert.deepEqual([base.protocol, base.hostname, base.pathname, version, name],
                 ['https:', '127.0.0.1', '/v1', cfg.version, 'openai']);
assert.notEqual(cfg.owner, cfg.peer);
const roles = new Map(['owner', 'peer'].map(role => ['Bearer ' + cfg[role], role]));
const fingerprint = buffer => ({sha256: createHash('sha256').update(buffer).digest('hex'), bytes: buffer.length});
const emit = value => process.stdout.write(JSON.stringify(value) + '\n');
let wire;
async function observe(input, init) {
  const request = new Request(input, init);
  const url = new URL(request.url);
  if (url.href === 'data:,' && request.method === 'GET') return fetch(request);
  assert.equal(url.origin, base.origin);
  assert.equal(wire, undefined);
  const role = roles.get(request.headers.get('authorization'));
  assert.ok(role);
  const kind = (request.headers.get('content-type') ?? '').split(';')[0];
  const body = kind === 'application/json' && request.body ? await request.clone().json() : null;
  const reply = await fetch(request, {redirect: 'error'});
  const mime = reply.headers.get('content-type').split(';')[0];
  const payload = mime === 'application/json' ? await reply.clone().json()
                                              : fingerprint(Buffer.from(await reply.clone().arrayBuffer()));
  wire = {method: request.method, path: url.pathname, query: url.search.slice(1), role,
          request_type: kind, body, mime, status: reply.status, trace: reply.headers.get('x-request-id'),
          reply: payload};
  return reply;
}
const clients = Object.fromEntries(['owner', 'peer'].map(role => [role, new OpenAI({
  apiKey: cfg[role], baseURL: cfg.base, fetch: observe, timeout: 45000, maxRetries: 0,
})]));
emit({version, mode: 'resource'});
for await (const line of lines) {
  const c = JSON.parse(line);
  const api = clients[c.role];
  const resources = {file: api.files, store: api.vectorStores, member: api.vectorStores.files,
                     response: api.responses};
  const params = {...c.params};
  if (c.resource === 'file' && c.op === 'create') {
    params.file = await toFile(Buffer.from(params.document.base64, 'base64'),
                              params.document.name, {type: 'text/plain'});
    delete params.document;
  }
  const args = Object.keys(params).length ? [...c.args, params] : c.args;
  let parsed;
  wire = undefined;
  try {
    const result = await resources[c.resource][c.op](...args);
    if (c.resource === 'file' && c.op === 'content') {
      parsed = fingerprint(Buffer.from(await result.arrayBuffer()));
    } else {
      parsed = result.body && Array.isArray(result.data) ? {...result.body, data: result.data} : result;
    }
  } catch (error) {
    if (!(error instanceof OpenAI.APIError) || error.status !== c.expected) throw error;
    parsed = null;
  }
  assert.ok(wire?.trace);
  emit({wire, parsed});
}
