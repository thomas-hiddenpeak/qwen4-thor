import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const args = JSON.parse(readFileSync(0, 'utf8'));
const endpoint = new URL(args.base);
assert.equal(endpoint.protocol, 'https:');
assert.equal(endpoint.hostname, '127.0.0.1');
assert.equal(endpoint.pathname, '/v1');
assert.ok(endpoint.port && !endpoint.username && !endpoint.password && !endpoint.search && !endpoint.hash);
const sdk = resolve(process.argv[2]);
assert.equal(args.sdk, 'node-' + JSON.parse(readFileSync(resolve(sdk, 'package.json'))).version);
const {default: OpenAI} = await import(pathToFileURL(resolve(sdk, 'index.mjs')).href);
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const rows = [];
const client = new OpenAI({baseURL: args.base, apiKey: args.key, maxRetries: 0, timeout: 12000,
  fetch: async (input, init) => {
    const request = new Request(input, init);
    assert.equal(request.method, 'POST');
    assert.equal(request.url, args.base + '/realtime/calls');
    assert.equal(request.headers.get('authorization'), 'Bearer ' + args.key);
    rows.push({method: request.method, path: new URL(request.url).pathname,
      lang: request.headers.get('x-stainless-lang'), version: request.headers.get('x-stainless-package-version'),
      content_type: request.headers.get('content-type'), request_sha256: sha(Buffer.from(await request.clone().arrayBuffer()))});
    return fetch(request);
  }});
let response;
const mode = typeof client.realtime.calls.create === 'function' ? 'resource' : 'generic';
if (mode === 'resource') {
  response = await client.realtime.calls.create(args.offer);
} else {
  const headers = {Accept: 'application/sdp'};
  let body = args.offer.sdp;
  if (Object.hasOwn(args.offer, 'session')) {
    body = new FormData();
    body.append('sdp', new Blob([args.offer.sdp], {type: 'application/sdp'}), 'offer.sdp');
    body.append('session', new Blob([JSON.stringify(args.offer.session)], {type: 'application/json'}), 'session.json');
  } else {
    headers['Content-Type'] = 'application/sdp';
  }
  response = await client.post('/realtime/calls', {body, headers}).asResponse();
}
assert.equal(rows.length, 1);
assert.equal(response.status, 201);
assert.equal(response.headers.get('content-type'), 'application/sdp');
const bytes = Buffer.from(await response.arrayBuffer());
process.stdout.write(JSON.stringify({...rows[0], sdk: args.sdk, mode, status: response.status,
  trace: response.headers.get('x-request-id'), location: response.headers.get('location'),
  answer: bytes.toString('utf8'), reply_sha256: sha(bytes)}) + '\n');
