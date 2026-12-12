import { strict as assert } from 'node:assert';
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import OpenAI from 'openai';

const [consumer, capture] = process.argv.slice(2);
const { observe } = await import(consumer);
const wire = JSON.parse(gunzipSync(readFileSync(capture)));
const { id } = JSON.parse(wire.stored);
const reads = [];
const sdk = new OpenAI({ apiKey: 'replay', baseURL: 'https://replay.invalid/v1',
  maxRetries: 0, fetch: async (input, init) => {
    const url = new URL(input.url ?? input);
    assert.equal(init?.method ?? input.method ?? 'GET', 'GET');
    assert.equal(url.pathname, '/v1/responses/' + id);
    assert(url.searchParams.toString().includes('code_interpreter_call.outputs'));
    const stream = url.searchParams.get('stream') === 'true';
    reads.push(stream);
    return new Response(stream ? wire.replay : wire.stored, {
      headers: { 'content-type': stream ? 'text/event-stream' : 'application/json' },
    });
  } });
const result = await observe(sdk, id);
assert.deepEqual(reads, [false, true]);
console.log(JSON.stringify(result));
