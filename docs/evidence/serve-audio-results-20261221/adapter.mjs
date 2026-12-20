import {appendFileSync, readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const path = process.env.Q4T_AUDIO_PEER;
const rows = JSON.parse(readFileSync(path,'utf8'));
const local = globalThis.fetch;
globalThis.fetch = async (input, init) => {
  const req = new Request(input,init);
  if (req.url === 'data:,') return local(req);
  const url = new URL(req.url);
  appendFileSync(path.replace(/\.json$/,'.trace'),url.pathname+'\n');
  assert.equal(url.hostname,'127.0.0.1');
  if (url.pathname.startsWith('/v1/audio/')) assert.equal(req.redirect,'error');
  const [status,media,body] = rows.shift();
  return new Response(Buffer.from(body,'base64'), {status,headers:{'content-type':media,'x-request-id':'req-replay'}});
};
