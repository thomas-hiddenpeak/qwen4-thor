import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [pkg, baseURL] = process.argv.slice(2);
assert.equal(new URL(baseURL).hostname, '127.0.0.1');
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const cases = JSON.parse(readFileSync(0, 'utf8'));
const rows = {};
const api = apiKey => new OpenAI({ apiKey, baseURL, timeout: 5000, maxRetries: 0 });

async function read(client, name, mode) {
  const c = cases[name];
  const key = name + '/' + mode;
  try {
    let result;
    let count = null;
    if (mode === 'json') {
      result = await client.responses.retrieve(c.id);
    } else {
      const start = mode === 'suffix' ? c.count - 1 : 0;
      const params = start ? { stream: true, starting_after: start - 1 } : { stream: true };
      const stream = await client.responses.retrieve(c.id, params);
      count = 0;
      for await (const event of stream) {
        assert.equal(event.sequence_number, start + count++);
        result = event.response;
      }
      assert.equal(count, c.count - start);
    }
    assert.equal(result.id, c.id);
    assert.equal(result.status, c.status);
    assert.deepEqual(result.output.map(item => item.type), c.kinds);
    rows[key] = [200, result.status, count];
  } catch (error) {
    if (!error.status) throw error;
    rows[key] = [error.status, error.code, null];
  }
}

const client = api('cpu-a');
for (const [name, c] of Object.entries(cases)) {
  if (c.original) {
    await read(client, name, 'full');
    if (['audio-replay', 'summary'].includes(name))
      await read(client, name, 'suffix');
  } else {
    await read(client, name, 'json');
    await read(client, name, ['text-delta', 'pcm-missing', 'web-source'].includes(name) ? 'suffix' : 'full');
  }
}
await read(api('cpu-b'), 'audio-replay', 'tenant');
console.log(JSON.stringify({ version: 'node-' + version, rows }));
