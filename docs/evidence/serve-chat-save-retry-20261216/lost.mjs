import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const pkg = process.argv[2];
const { default: OpenAI, APIConnectionError, NotFoundError } =
  await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const version = JSON.parse(readFileSync(resolve(pkg, 'package.json'))).version;
const data = JSON.parse(readFileSync(0, 'utf8'));
const baseURL = 'https://q4t.invalid/v1';
const rows = [];
for (const stream of [false, true]) {
  for (const [retries, available] of [[1, true], [0, true], [0, false]]) {
    const requests = [];
    const client = () => new OpenAI({maxRetries:1, apiKey:'fixture', baseURL,
      fetch: async (url, init) => {
        const route = baseURL + '/chat/completions';
        const attempt = new Headers(init.headers).get('x-stainless-retry-count');
        if (init.method === 'POST') {
          assert.equal(String(url), route);
          const body = JSON.parse(init.body);
          assert.equal(body.store, true);
          assert.equal(body.stream, stream);
          assert.equal(body.request_id, data.id);
          assert.equal(body.cancel_token, 'a'.repeat(64));
          assert.deepEqual(body.messages, data.messages);
          requests.push(['POST', attempt]);
          throw new TypeError('lost before headers');
        }
        assert.equal(init.method, 'GET');
        assert.equal(String(url), route + '/' + data.id);
        requests.push(['GET', attempt]);
        return new Response(available ? data.detail : data.absent,
          {status:available ? 200 : 404, headers:{'content-type':'application/json'}});
      },
    });
    await assert.rejects(async () => {
      await client().chat.completions.create({model:data.model,messages:data.messages,stream,
        store:true,request_id:data.id,cancel_token:'a'.repeat(64)}, {maxRetries:retries});
    }, APIConnectionError);
    let outcome = null;
    try {
      const result = await client().chat.completions.retrieve(data.id, {maxRetries:0});
      assert.equal(result.id, data.id);
      assert.equal(result.model, data.model);
      outcome = result.choices[0].message.content;
    } catch (exc) {
      if (!(exc instanceof NotFoundError)) throw exc;
    }
    rows.push({stream,retries,available,requests,outcome});
  }
}
console.log(JSON.stringify({sdk:'node-'+version, rows}));
