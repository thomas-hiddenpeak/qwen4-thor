// Use the actual browser URLs and owner API issued before a managed recovery.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const chunk of process.stdin) input += chunk;
const plan = JSON.parse(input);
const {OpenAI, version} = loadSdk(plan.sdk);
const origin = new URL(plan.base);
assert.ok(['http:', 'https:'].includes(origin.protocol) && origin.hostname === '127.0.0.1' && origin.pathname === '/v1');
const file = readFileSync(new URL('../../tests/fixtures/file_images/original.png', import.meta.url));
assert.equal(file.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
const sha = data => createHash('sha256').update(data).digest('hex');
const traces = [];
let requests = 0;
async function observed(input, options) {
  const request = new Request(input, options);
  const url = new URL(request.url);
  if (url.href === 'data:,' && request.method === 'GET') return fetch(request);
  assert.equal(url.origin, origin.origin);
  assert.ok(url.pathname.startsWith('/v1/'));
  assert.ok(++requests <= 8);
  const response = await fetch(request, {redirect: 'error', signal: AbortSignal.timeout(45000)});
  const trace = response.headers.get('x-request-id');
  assert.ok(trace && !traces.some(row => row.trace === trace));
  traces.push({method:request.method, path:url.pathname, status:response.status, trace});
  return response;
}
const clients = key => new OpenAI({baseURL:plan.base, apiKey:key, fetch:observed, maxRetries:0, timeout:45000});
const owner = clients(plan.key);
const peer = clients(plan.other);
const missing = error => error instanceof OpenAI.NotFoundError && error.status === 404;
async function reserve(session, name) {
  const res = await observed(plan.base + '/chatkit', {method:'POST',
    headers:{Authorization:'Bearer '+session, 'Content-Type':'application/json'},
    body:JSON.stringify({type:'attachments.create', params:{name, mime_type:'image/png', size:file.length}})});
  assert.equal(res.status,200);
  const asset = await res.json();
  assert.equal(asset.type,'image');
  assert.equal(asset.upload_descriptor.method,'PUT');
  assert.ok(asset.upload_descriptor.headers.Authorization.startsWith('Bearer ckup_q4t2.'));
  assert.equal(new URL(asset.upload_descriptor.url).origin,origin.origin);
  assert.ok(asset.preview_url.startsWith(asset.upload_descriptor.url+'/preview?ticket=ckpv_q4t2.'));
  return {id:asset.id, upload:asset.upload_descriptor, preview:asset.preview_url};
}
async function put(asset) {
  const req = asset.upload;
  const response = await observed(req.url, {method:req.method, headers:req.headers, body:file});
  assert.equal(response.status,200);
  await response.arrayBuffer();
}
async function preview(asset, status) {
  const res = await observed(asset.preview);
  assert.equal(res.status,status);
  if (status !== 200) {
    assert.ok((await res.json()).error.code);
    return null;
  }
  assert.equal(res.headers.get('content-type'),'image/png');
  assert.match(res.headers.get('cache-control'),/no-store/);
  const png = Buffer.from(await res.arrayBuffer());
  assert.equal(png.subarray(0,8).toString('hex'),'89504e470d0a1a0a');
  return sha(png);
}
let result;
if (plan.phase === 'prepare') {
  const agent = await owner.beta.agents.create({model:plan.model});
  const grant = await owner.beta.chatkit.sessions.create({user:'project-release-reader', workflow:{id:agent.id},
    chatkit_configuration:{file_upload:{enabled:true, max_files:2, max_file_size:1}}});
  const first = await reserve(grant.client_secret,'published.png');
  await put(first);
  const previewHash = await preview(first,200);
  const pending = await reserve(grant.client_secret,'pending.png');
  assert.notEqual(first.id,pending.id);
  await preview(pending,404);
  await assert.rejects(peer.files.retrieve(first.id),missing);
  result = {retained:{session:grant.id, first, pending, previewHash}, published:first.id,
            pending:pending.id, preview_sha256:previewHash, source_sha256:sha(file)};
} else {
  assert.equal(plan.phase,'restore');
  const {session, first, pending, previewHash} = plan.retained;
  assert.equal(await preview(first,200),previewHash);
  await put(pending);
  assert.equal(await preview(pending,200),previewHash);
  const original = Buffer.from(await (await owner.files.content(pending.id)).arrayBuffer());
  assert.deepEqual(original,file);
  await assert.rejects(peer.files.retrieve(pending.id),missing);
  const cancelled = await owner.beta.chatkit.sessions.cancel(session);
  assert.equal(cancelled.status,'cancelled');
  await preview(first,401);
  await preview(pending,401);
  result = {published:first.id, pending:pending.id, preview_sha256:previewHash, source_sha256:sha(original), revoked:2};
}
assert.equal(requests,8);
process.stdout.write(JSON.stringify({version,traces,...result})+'\n');
