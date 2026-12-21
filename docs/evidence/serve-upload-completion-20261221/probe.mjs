import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const fromPath = path => import(pathToFileURL(resolve(path)));
const version = JSON.parse(readFileSync(resolve(process.argv[2], 'package.json'))).version;
assert.equal('node-' + version, process.argv[3]);
const {default:OpenAI} = await fromPath(process.argv[2] + '/index.mjs');
const writer = await fromPath('tools/serve_responses/write_client.mjs');
const data = JSON.parse(readFileSync(0, 'utf8'));
const {original, request, digest} = data;
const source = Buffer.from(data.data, 'base64');
let test, sent, row;
const client = new OpenAI({
  apiKey:'fixture', baseURL:'https://fixture.invalid/record/v1', maxRetries:2,
  fetch:async (url, init) => {
    const u = new URL(url);
    const headers = new Headers(init.headers);
    sent.push([init.method, u.pathname + u.search, headers.get('idempotency-key'),
      init.body ? JSON.parse(init.body) : null]);
    assert.equal(u.origin, 'https://fixture.invalid');
    assert.equal(init.redirect, 'error');
    const status = test === 'conflict' ? 409 :
      test === 'missing' && sent.length === 2 ? 404 :
      test === 'gone' && sent.length === 2 ? 410 : 200;
    if (status !== 200) {
      return Response.json({error:{message:'unavailable'}}, {status, headers:{'x-should-retry':'true'}});
    }
    if (sent.length === 1) return Response.json(row);
    assert.equal(headers.get('accept-encoding'), 'identity');
    const split = Math.floor(source.length / 2);
    const chunks = [source.subarray(0, split), source.subarray(split)];
    if (test === 'reversed') chunks.reverse();
    if (test === 'truncated') chunks.pop();
    return new Response(new ReadableStream({pull(c) {
      if (chunks.length) c.enqueue(chunks.shift());
      else if (test === 'late') c.error(new Error('late disconnect'));
      else c.close();
    }}), {headers:{'content-type':'application/octet-stream', 'content-length':String(source.length)}});
  },
});

const out = {};
for (const [name, count] of Object.entries(data.cases)) {
  test = name;
  sent = [];
  row = structuredClone(original);
  if (test === 'substituted') row.file.id = 'file_' + 'a'.repeat(32);
  if (test === 'changed') row.id = 'upload_' + 'a'.repeat(32);
  if (['pending', 'expired', 'cancelled'].includes(test)) {
    row.status = test;
    delete row.file;
  }
  const opts = {key:'create', uploadId:test === 'identity' ? null : original.id,
    capabilities:test === 'unavailable' ? {} : data.caps};
  let verified, result;
  try {
    if (data.control) {
      const current = await writer.recoverUploadWrite(client, request, opts);
      verified = await writer.verifyFileContent(client, current.file.id,
        {expectedBytes:current.bytes, sha256:digest});
    } else {
      verified = await writer.verifyCompletedUpload(client, request, {...opts,
        fileId:test === 'unknown' ? null : original.file.id, sha256:test === 'digest' ? null : digest});
    }
    result = 'ok';
  } catch (e) {
    result = e.constructor.name;
  }
  const expected = [['POST', '/record/v1/uploads', 'create', {...request, q4t_replay_only:true}]];
  if (count === 2) expected.push(['GET', '/record/v1/files/' + row.file.id + '/content', null, null]);
  assert.deepEqual(sent, expected.slice(0, count), test + ' ' + result);
  if (verified) {
    const content = {bytes:source.length, file_id:row.file.id, sha256:digest};
    assert.deepEqual(verified, data.control ? content : {upload:original, content});
  }
  out[test] = [result, sent.length, Boolean(verified)];
}
console.log(JSON.stringify(out));
