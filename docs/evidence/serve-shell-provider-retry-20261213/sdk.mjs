import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const sdk = process.argv[2];
const {default: OpenAI} = await import(pathToFileURL(resolve(sdk, 'index.mjs')));
const name = 'node-' + JSON.parse(readFileSync(resolve(sdk, 'package.json'))).version;
const events = [];
const fetch = async (input, init) => {
  assert.equal(init?.method ?? input.method, 'POST');
  assert.equal(new URL(input.url ?? input).pathname, '/v1/responses');
  const response = await globalThis.fetch(input, init);
  const data = new Uint8Array(await response.clone().arrayBuffer());
  events.push({status:response.status, retry:response.headers.get('x-should-retry'),
               sha256:createHash('sha256').update(data).digest('hex')});
  return response;
};
const client = new OpenAI({apiKey:process.env.Q4T_CLIENT_KEY, baseURL:process.env.Q4T_CLIENT_URL, fetch});
const cases = {};
for (const test of ['auth', 'busy', 'limited', 'forbidden']) {
  events.length = 0;
  let outcome;
  try {
    outcome = (await client.responses.create({model:'fixture', input:name + '/' + test})).output_text;
  } catch (error) {
    if (!(error instanceof OpenAI.InternalServerError) || error.status !== 502) throw error;
    outcome = error.code;
  }
  cases[test] = {outcome, responses:[...events]};
}
console.log(JSON.stringify({client:name, cases}));
