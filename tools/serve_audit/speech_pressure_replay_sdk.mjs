// Exercise the same six exchanges with one installed official Node client.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const cfg = JSON.parse(readFileSync(0, 'utf8'));
const base = new URL(cfg.base);
assert.equal(base.protocol, 'http:');
assert.equal(base.hostname, '127.0.0.1');
assert.equal(base.pathname, '/v1');
const root = resolve(process.argv[2]);
const {name, version} = JSON.parse(readFileSync(resolve(root, 'package.json')));
assert.equal(name, 'openai');
assert.equal(version, cfg.version);
const {default: OpenAI, toFile} = await import(pathToFileURL(resolve(root, 'index.mjs')));
const seen = [];
async function observe(input, init) {
  const request = new Request(input, init);
  const url = new URL(request.url);
  assert.equal(url.origin, base.origin);
  const response = await fetch(request);
  seen.push({status: response.status, method: request.method, path: url.pathname,
             trace: response.headers.get('x-request-id')});
  return response;
}
const client = new OpenAI({apiKey: 'replay', baseURL: cfg.base, maxRetries: 0, timeout: 10000, fetch: observe});
const audio = readFileSync(cfg.audio);
const rows = [];
for (const kind of ['asr','chat','asr','tts','chat','tts']) {
  try {
    let value;
    if (kind === 'asr') {
      const result = await client.audio.transcriptions.create({model: 'qwen3-asr-0.6b',
          file: await toFile(audio, 'asr_zh.wav', {type: 'audio/wav'}), language: 'zh', response_format: 'json'});
      value = result.text;
    } else if (kind === 'tts') {
      const speech = await client.audio.speech.create({model: 'qwen3-tts-12hz-1.7b-customvoice',
          input: '你好。', voice: 'vivian', response_format: 'wav'});
      value = createHash('sha256').update(Buffer.from(await speech.arrayBuffer())).digest('hex');
    } else {
      const chat = await client.chat.completions.create({model: 'qwen3.8-flash-next',
          messages: [{role: 'user', content: 'Compute 17 + 25.'}]});
      value = chat.choices[0].message.content.trim();
    }
    rows.push({kind, value});
  } catch (error) {
    assert.ok(error instanceof OpenAI.APIError);
    assert.equal(error.status, 503);
    rows.push({kind, code: error.code, type: error.error?.type, exception: error.constructor.name, sdk_status: error.status});
  }
}
assert.equal(rows.length, 6);
assert.equal(seen.length, 6);
console.log(JSON.stringify({client: 'node-'+version, rows: rows.map((row, i) => ({...row, ...seen[i]}))}));
