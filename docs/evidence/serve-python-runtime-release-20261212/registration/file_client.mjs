import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {gunzipSync} from 'node:zlib';

const [root, capture] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(root, 'index.mjs')));
const wire = JSON.parse(gunzipSync(readFileSync(capture)));
const [stored] = JSON.parse(wire.committed).data;
const path = '/v1/containers/' + stored.container_id + '/files';
const routes = [['empty', path], ['committed', path], ['content', path + '/' + stored.id + '/content']];
const seen = [];
const fetch = async (input, init) => {
  const url = new URL(input.url ?? input);
  const [name, route] = routes[seen.length];
  assert.equal(init?.method ?? input.method, 'GET');
  assert.equal(url.pathname, route);
  assert.equal(url.search, '');
  seen.push(name);
  return new Response(wire[name], {headers: {'content-type': name === 'content' ? 'application/octet-stream' : 'application/json'}});
};
const client = new OpenAI({apiKey: 'offline', baseURL: 'https://fixture.invalid/v1', maxRetries: 0, fetch});
const files = client.containers.files;
assert.deepEqual((await files.list(stored.container_id)).data, []);
const [file] = (await files.list(stored.container_id)).data;
assert.equal(file.id, stored.id);
assert.equal(file.container_id, stored.container_id);
assert.equal(file.path, stored.path);
const response = await files.content.retrieve(file.id, {container_id: file.container_id});
const data = Buffer.from(await response.arrayBuffer());
assert.equal(file.bytes, data.length);
assert.deepEqual(data, Buffer.from('X'));
assert.deepEqual(seen, ['empty', 'committed', 'content']);
console.log(JSON.stringify({version: JSON.parse(readFileSync(resolve(root, 'package.json'))).version, requests: seen,
  file: file.id, container: file.container_id, path: file.path, bytes: data.length,
  content_sha256: createHash('sha256').update(data).digest('hex')}));
