import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const plan = JSON.parse(readFileSync(0, 'utf8'));
const version = JSON.parse(readFileSync(resolve(plan.sdk, 'package.json'))).version;
const { default: OpenAI } = await import(pathToFileURL(resolve(plan.sdk, 'index.mjs')));
const sdk = new OpenAI({ apiKey: process.env.Q4T_AUDIO_TEST_KEY, baseURL: plan.base,
                        maxRetries: 0, timeout: 120000 });
const events = await sdk.responses.retrieve(plan.id, { stream: true, include_obfuscation: false });
const rows = [], data = [], transcripts = [];
let completed;
for await (const event of events) {
  rows.push({type: event.type, sequence: event.sequence_number});
  if (event.type === 'response.audio.delta') data.push(event.delta);
  if (event.type === 'response.audio.transcript.delta') transcripts.push(event.delta);
  if (event.type === 'response.completed') completed = event.response;
}
const pcm = Buffer.from(data.join(''), 'base64');
if (completed?.status !== 'completed' || !pcm.length) throw Error('Missing audio completion');
console.log(JSON.stringify({version, id: completed.id, rows, bytes: pcm.length,
  sha256: createHash('sha256').update(pcm).digest('hex'), transcript: transcripts.join('')}));
