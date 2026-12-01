// Issue one upload or file request through the selected Node SDK.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync, realpathSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const config = JSON.parse(readFileSync(0, 'utf8'));
const root = realpathSync(process.argv[2]);
const {version, name} = JSON.parse(readFileSync(resolve(root, 'package.json')));
assert.equal(name, 'openai');
assert.equal(version, config.version);
assert.equal(new URL(config.base).hostname, '127.0.0.1');
const {default: OpenAI} = await import(pathToFileURL(resolve(root, 'index.mjs')));
const wire = [];
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const client = new OpenAI({baseURL: config.base, apiKey: config.key, maxRetries: 0,
  timeout: 15000, fetch: async (url, init) => {
    if (url === 'data:,') return fetch(url, init);
    const request = new Request(url, init);
    const target = new URL(request.url);
    assert.equal(target.origin, new URL(config.base).origin);
    const observed = {};
    if (config.ca) {
      assert.equal(target.protocol, 'https:');
      assert.equal(request.headers.get('authorization'), 'Bearer ' + config.key);
      observed.lang = request.headers.get('x-stainless-lang');
      observed.version = request.headers.get('x-stainless-package-version');
      observed.request_sha256 = digest(Buffer.from(await request.clone().arrayBuffer()));
    }
    const response = await fetch(request);
    if (config.ca) observed.reply_sha256 = digest(Buffer.from(await response.clone().arrayBuffer()));
    wire.push({method: request.method, path: target.pathname, query: target.search.slice(1),
               status: response.status, trace: response.headers.get('x-request-id'), ...observed});
    return response;
  }});
let data;
try {
  switch (config.action) {
    case 'upload':
      data = await client.uploads.create(config.body);
      break;
    case 'part': {
      const bytes = Buffer.from(config.body.data, 'base64');
      data = await client.uploads.parts.create(config.id, {data: new File([bytes], 'part.bin')});
      break;
    }
    case 'complete':
      data = await client.uploads.complete(config.id, config.body);
      break;
    case 'cancel':
      data = await client.uploads.cancel(config.id);
      break;
    case 'retrieve':
      data = await client.files.retrieve(config.id);
      break;
    case 'list': {
      const page = await client.files.list({purpose: 'user_data', limit: 50});
      data = {ids: page.data.map(file => file.id), has_more: page.has_more};
      break;
    }
    case 'download': {
      const response = await client.files.content(config.id);
      const content = Buffer.from(await response.arrayBuffer());
      data = {bytes: content.length, sha256: digest(content)};
      break;
    }
    case 'delete':
      data = await client.files.delete(config.id);
      break;
    default:
      throw Error('Unknown upload handoff operation');
  }
} catch (error) {
  if (!(error instanceof OpenAI.APIError) || !error.status) throw error;
  data = {error: error.code, status: error.status};
}
assert.equal(wire.length, 1);
console.log(JSON.stringify({sdk: 'node-' + version, wire: wire[0], data}));
