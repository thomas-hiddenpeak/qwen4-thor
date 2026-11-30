import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync, realpathSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const root = realpathSync(process.argv[2]);
const plan = JSON.parse(readFileSync(0, 'utf8'));
const pkg = JSON.parse(readFileSync(resolve(root, 'package.json')));
assert.equal(pkg.name, 'openai');
assert.equal(plan.sdk, 'node-' + pkg.version);
const base = new URL(plan.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
assert.equal(base.pathname, '/v1');
const { default: OpenAI, toFile } = await import(pathToFileURL(resolve(root, 'index.mjs')));
const audio = readFileSync(plan.audio);
const rows = [];
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const client = new OpenAI({baseURL:plan.base,apiKey:plan.key,timeout:90000,maxRetries:0,
  fetch: async (url, options) => {
    if (url === 'data:,') return fetch(url, options);
    const request = new Request(url, options);
    const target = new URL(request.url);
    assert.equal(target.origin, base.origin);
    const parts = await request.clone().formData();
    const form = {};
    for (const [name, value] of parts) {
      assert.ok(!Object.hasOwn(form, name));
      if (typeof value === 'string') form[name] = value;
      else {
        assert.equal(name,'file');
        assert.equal(value.type,'audio/wav');
        const bytes = Buffer.from(await value.arrayBuffer());
        form[name] = {bytes:bytes.length,sha256:sha(bytes)};
      }
    }
    const response = await fetch(request);
    const bytes = Buffer.from(await response.clone().arrayBuffer());
    assert.ok(bytes.length < 32768);
    rows.push({method:request.method,path:target.pathname,query:target.search.slice(1),form,
      status:response.status,trace:response.headers.get('x-request-id'),content_type:response.headers.get('content-type'),
      response:bytes.toString('utf8'),reply_sha256:sha(bytes)});
    return response;
  }});
for (const fields of plan.requests) {
  try {
    const value = await client.audio.translations.create({...fields,file:await toFile(audio,'speech.wav',{type:'audio/wav'})});
    rows.at(-1).parsed = value;
  } catch (error) {
    if (!Number.isInteger(error.status) || !rows.length) throw error;
    rows.at(-1).error = {status:error.status,code:error.code};
  }
}
console.log(JSON.stringify({sdk:plan.sdk,rows}));
