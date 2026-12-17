import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const { ChatClient } = await import(pathToFileURL(resolve(process.argv[2], 'tools/examples/js/chat_client.mjs')));
const { default: OpenAI } = await import(pathToFileURL(resolve(process.argv[3], 'index.mjs')));
const version = JSON.parse(readFileSync(resolve(process.argv[3], 'package.json'))).version;
const { requests, wire } = JSON.parse(readFileSync(0, 'utf8'));
const calls = [];
const api = new ChatClient(OpenAI, { baseURL:'https://q4t.invalid/v1', apiKey:'fixture',
  fetchImpl: async (url, init) => {
    const u = new URL(url), name = 'stale-first-detail', r = requests[name];
    assert.equal(u.origin, 'https://q4t.invalid');
    assert.equal(init.method, 'GET');
    assert.equal(u.pathname + u.search, r.path);
    calls.push([name, r.status, new Headers(init.headers).get('x-stainless-retry-count')]);
    return new Response(wire[name + '.wire'], {status:r.status,
      headers:{'content-type':r.media, 'x-should-retry':r.retry[0]}});
  }});
const input = JSON.parse(wire['create-a.request']);
await assert.rejects(api.storedTurn(input.request_id, input, {
  expectedHistoryId:requests['create-a'].history[0] }), {status:409,code:'stored_chat_history_changed'});
assert.deepEqual(calls, [['stale-first-detail',409,'0']]);
console.log(JSON.stringify({['node-'+version]:{async:calls}}));
