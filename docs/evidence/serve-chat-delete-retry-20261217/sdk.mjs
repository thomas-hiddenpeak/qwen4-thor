import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const root = process.argv[2];
const {default: OpenAI} = await import(pathToFileURL(resolve(root, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(root, 'package.json')));
const node = {};
for (const mode of ['lost', 'conflict']) {
  const trace = node[mode] = [];
  const client = new OpenAI({
    baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture', maxRetries: 2,
    fetch: async (url, init) => {
      assert.equal(init.method, 'DELETE');
      assert.equal(String(url), 'https://q4t.invalid/v1/chat/completions/chatcmpl_test');
      trace.push(new Headers(init.headers).get('x-stainless-retry-count'));
      if (mode === 'lost' && trace.length === 1) throw new Error('reply dropped');
      return Response.json({error: {code: 'stored_write_outcome_unknown',
                                    message: 'Outcome unknown'}},
                           {status: 409, headers: {'x-should-retry': 'false'}});
    },
  });
  await assert.rejects(async () => client.chat.completions.delete('chatcmpl_test'),
                       error => error.status === 409);
}
console.log(JSON.stringify({version, reports: {node}}));
