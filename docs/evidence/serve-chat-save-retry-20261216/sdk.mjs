import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const pkg = process.argv[2];
const { default: OpenAI, APIError } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const version = JSON.parse(readFileSync(resolve(pkg, 'package.json'))).version;
const cases = JSON.parse(readFileSync(0, 'utf8'));
const outcomes = [];
for (const test of cases) {
  const attempts = [];
  const client = new OpenAI({
    apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 1,
    fetch: async (url, init) => {
      assert.equal(String(url), 'https://q4t.invalid/v1/chat/completions');
      assert.equal(init.method, 'POST');
      const req = JSON.parse(init.body);
      assert.equal(req.store, true);
      assert.equal(req.stream, test.stream);
      attempts.push(new Headers(init.headers).get('x-stainless-retry-count'));
      return new Response(test.body, {status: test.status, headers: test.headers});
    },
  });
  try {
    await client.chat.completions.create({model:'q4t',store:true,stream:test.stream,
      messages:[{role:'user',content:'test'}]});
    throw Error('Accepted an error response');
  } catch (exc) {
    if (!(exc instanceof APIError)) throw exc;
    outcomes.push({name:test.name, attempts, status:exc.status, code:exc.code, param:exc.param,
                   retry:exc.headers.get('x-should-retry')});
  }
}
console.log(JSON.stringify({sdk:'node-'+version, outcomes}));
