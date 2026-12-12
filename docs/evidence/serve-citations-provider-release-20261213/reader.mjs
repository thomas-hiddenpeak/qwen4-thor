import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const plan = JSON.parse(readFileSync(0, 'utf8'));
const {default: OpenAI} = await import(pathToFileURL(resolve(plan.sdk, 'index.mjs')));
const routes = [];
const client = new OpenAI({
  baseURL: plan.base, apiKey: process.env.Q4T_SHELL_TEST_KEY, timeout: 35000,
  fetch: async (input, init) => {
    routes.push([init?.method ?? input.method, new URL(input.url ?? input).pathname]);
    return globalThis.fetch(input, init);
  },
});
const message = await client.beta.threads.messages.retrieve(plan.message, {thread_id: plan.thread});
assert.deepEqual(routes, [['GET', '/v1/threads/'+plan.thread+'/messages/'+plan.message]]);
assert.equal(message.run_id, plan.id);
assert.equal(message.content.length, 1);
const text = message.content[0].text;
assert.equal(text.annotations.length, 1);
const ref = text.annotations[0];
assert.equal(ref.file_citation.file_id, plan.file);
assert.equal(ref.text, '[file:'+plan.file+']');
assert.equal([...text.value].slice(ref.start_index,ref.end_index).join(''), ref.text);
const version = JSON.parse(readFileSync(resolve(plan.sdk, 'package.json'))).version;
console.log(JSON.stringify({version, id: message.run_id, message:message.id, thread:message.thread_id,
                            answer:text.value, citation:ref, requests:routes.length}));
