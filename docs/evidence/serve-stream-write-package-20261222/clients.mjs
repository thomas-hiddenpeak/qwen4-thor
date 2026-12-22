import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [dir, sdk] = process.argv.slice(2);
const load = (root, name) => import(pathToFileURL(resolve(root, name)));
const {default: OpenAI} = await load(sdk, 'index.mjs');
const {version} = JSON.parse(readFileSync(resolve(sdk, 'package.json')));
const {recoverStoredResponse} = await load(dir, 'stream_client.mjs');
const {singleWriteClient} = await load(dir, 'write_client.mjs');
const {rows, capabilities} = JSON.parse(readFileSync(0, 'utf8'));
const results = [];
for (const {name, body, raw, response_id} of rows) {
  for (const beta of [false, true]) {
    const requests = [];
    const client = new OpenAI({apiKey: 'sample', baseURL: 'https://q4t.invalid/v1', maxRetries: 2,
      fetch: async (url, init) => {
        const target = new URL(url), headers = new Headers(init.headers);
        assert.equal(target.origin, 'https://q4t.invalid');
        requests.push([init.method, target.pathname + target.search, headers.get('idempotency-key'),
          headers.get('x-stainless-retry-count'), JSON.parse(init.body)]);
        if (requests.length === 1) throw new Error('lost');
        assert.equal(requests.length, 2);
        assert.equal(requests[1][4].q4t_replay_only, true);
        return new Response(raw, {headers: {
          'content-type': body.stream ? 'text/event-stream' : 'application/json',
        }});
      }});
    const key = name + (beta ? '-beta' : '-regular');
    const writer = singleWriteClient(client);
    const headers = {'Idempotency-Key': key};
    await assert.rejects(beta && !writer.beta.responses
      ? writer.post('/responses?beta=true', {body, headers})
      : (beta ? writer.beta.responses : writer.responses).create(body, {headers}),
      OpenAI.APIConnectionError);
    assert.equal(requests.length, 1);
    const result = await recoverStoredResponse(client, body, {beta, key, capabilities});
    assert.equal(result.id, response_id);
    assert.equal(result.status, 'completed');
    assert.equal(result.output[0].content[0].text.trim(), '42');
    assert.equal(client.maxRetries, 2);
    results.push([key, result.id, requests]);
  }
}
console.log(JSON.stringify({version, async_: results}));
