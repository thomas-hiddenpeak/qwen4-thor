import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {pathToFileURL} from 'node:url';

const [modulePath] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(join(modulePath, 'index.mjs')));
const manifest = JSON.parse(readFileSync(join(modulePath, 'package.json')));
const results = [];
for (const record of JSON.parse(readFileSync(0, 'utf8'))) {
  const requests = [];
  const client = new OpenAI({apiKey: 'replay', baseURL: 'http://q4t.invalid/v1', maxRetries: 0,
    fetch: async (target, options) => {
      const url = new URL(typeof target === 'string' ? target : target.url ?? target);
      assert.equal(url.hostname, 'q4t.invalid');
      requests.push([options.method, url.pathname]);
      return new Response(Buffer.from(record.wire, 'utf8'), {status: 200, headers: {
        'content-type': record.stream ? 'text/event-stream' : 'application/json'}});
    }});
  const response = record.retrieve ? await client.chat.completions.retrieve(record.frames[0].id)
    : await client.chat.completions.create({model: 'q4t', messages: [{role: 'user', content: 'read'}],
      stream: record.stream});
  const values = [];
  if (record.stream) {
    for await (const chunk of response) values.push(chunk);
  } else values.push(response);
  assert.deepEqual(values, record.frames, record.name);
  assert.deepEqual(requests, [[record.method, record.path]]);
  results.push({case: record.name, frames: values.length});
}
console.log(JSON.stringify({sdk:'node-'+manifest.version, cases:results}));
