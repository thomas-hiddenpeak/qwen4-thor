// Observe one installed SDK registry operation, including the actual uploaded bytes.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const root = resolve(process.argv[2]);
const c = JSON.parse(readFileSync(0, 'utf8'));
const pkg = JSON.parse(readFileSync(resolve(root, 'package.json')));
assert.deepEqual([pkg.name, pkg.version], ['openai', c.version]);
const { default: OpenAI, toFile } = await import(pathToFileURL(resolve(root, 'index.mjs')));
const base = new URL(c.base);
assert.deepEqual([base.protocol, base.hostname, base.pathname], ['https:', '127.0.0.1', '/v1']);
let wire;
async function capture(input, init) {
  const req = new Request(input, init);
  const url = new URL(req.url);
  if (url.href === 'data:,' && req.method === 'GET') return fetch(req);
  assert.equal(url.origin, base.origin);
  assert.equal(req.headers.get('authorization'), 'Bearer ' + c.owner);
  assert.equal(wire, undefined);
  let body = null;
  if (req.body) {
    const fields = [...await req.clone().formData()];
    assert.equal(fields.length, 1);
    const [[field, file]] = fields;
    assert.equal(field, 'files');
    const bytes = Buffer.from(await file.arrayBuffer());
    body = {field, filename: file.name, mime: file.type, bytes: bytes.length,
      sha256: createHash('sha256').update(bytes).digest('hex')};
  }
  const response = await fetch(req, {redirect: 'error'});
  wire = {role: 'owner', method: req.method, path: url.pathname, query: url.search.slice(1), body,
    trace: response.headers.get('x-request-id'), status: response.status,
    mime: response.headers.get('content-type').split(';')[0], reply: await response.clone().json()};
  return response;
}
const api = new OpenAI({apiKey: c.owner, baseURL: c.base, maxRetries: 0, timeout: 20000, fetch: capture});
let parsed;
try {
  if (c.op === 'create') {
    const file = await toFile(Buffer.from(c.archive, 'base64'), 'release-reader.zip', {type: 'application/zip'});
    parsed = await api.skills.create({files: file});
  } else {
    assert.ok(['retrieve', 'delete'].includes(c.op));
    parsed = await api.skills[c.op](c.ident);
  }
} catch (err) {
  if (!(err instanceof OpenAI.NotFoundError) || c.expected_error !== 404) throw err;
  parsed = null;
}
assert.ok(wire?.trace);
process.stdout.write(JSON.stringify({wire, parsed}));

