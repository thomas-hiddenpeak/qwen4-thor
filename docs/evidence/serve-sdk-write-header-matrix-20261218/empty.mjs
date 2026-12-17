import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const config = JSON.parse(readFileSync(0, 'utf8'));
const {default: OpenAI} = await import(pathToFileURL(resolve(config.sdk, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(config.sdk, 'package.json')));
assert.equal(version, '6.34.0');
const baseURL = 'http://127.0.0.1:'+config.port+'/v1';
const received = [];
const target = '/agents/sessions/agent_session_1/events';
const headers = {'OpenAI-Beta':'agents=v1', 'Idempotency-Key':'stable'};
const client = new OpenAI({
  apiKey:config.fixture, baseURL, maxRetries:2, timeout:4500,
  fetch:async (url, opts) => {
    assert.equal(String(url), baseURL+target);
    const result = await fetch(url,opts);
    received.push({status:result.status,length:result.headers.get('content-length'),
      type:result.headers.get('content-type')});
    if (received.length === 1) {
      assert.equal(await result.text(), '');
      throw new Error('lost acknowledgement');
    }
    return result;
  },
});
const value = await client.post(target,{headers,body:{events:[{type:'agent.session.input.cancel'}]}});
assert.equal(value,undefined);
assert.equal(received.length,2);
assert.ok(received.every(r=>r.status===202 && r.length==='0'));
console.log(JSON.stringify({version,received}));
