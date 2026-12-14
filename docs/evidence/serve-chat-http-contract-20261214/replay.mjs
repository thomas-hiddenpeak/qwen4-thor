// Use the recorded body exactly unless the case changes a specific error field.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
const [reader, directory, version, base] = process.argv.slice(2);
const { loadSdk } = await import(pathToFileURL(resolve('tools/serve_protocol/sdk.mjs')));
const { OpenAI } = loadSdk(directory, version);
const { ChatClient, prepareToolCalls } = await import(pathToFileURL(resolve(reader)));
const observations = {};
const model = 'qwen3.8-flash-next';
for (const mode of ['auto-json', 'parallel', 'models']) {
  const stream = mode === 'parallel';
  const original = mode === 'models' ? JSON.stringify({object:'list', data:[{id:model, object:'model'}]})
    : readFileSync(resolve(base, mode+'.wire'), 'utf8');
  const type = stream ? 'text/event-stream' : 'application/json';
  const cases = [
    ['original', 200, type], ['charset', 200, type+'; charset=utf-8'],
    ['created', 201, type], ['accepted', 202, type], ['partial', 206, type],
    ['wrong-type', 200, stream ? 'text/plain' : 'application/problem+json'],
    ['missing-type', 200, null],
  ];
  if (mode !== 'models') for (const field of [null, false, 0, '']) {
    cases.push(['error-'+JSON.stringify(field), 200, type,
      original.replace('{', '{"error":'+JSON.stringify(field)+',')]);
  }
  for (const [key, status, mime, wire = original] of cases) {
    const raw = Buffer.from(wire);
    let attempts = 0;
    const client = new ChatClient(OpenAI, { fetchImpl: async () => {
      ++attempts;
      return new Response(raw, { status, headers: mime ? {'content-type':mime} : {} });
    }});
    let result;
    try {
      if (mode === 'models') result = (await client.models()).models.data.map(entry => entry.id);
      else {
        const response = await client.chat({ model, messages:[{role:'user', content:'fixture'}], stream,
          ...(stream ? {stream_options:{include_usage:true}} : {}) });
        result = prepareToolCalls(response, { read_project_record() {} }).map(call => call.arguments.path);
      }
    } catch (error) {
      const receipt = error.capture?.[0];
      result = { error:error.constructor.name, captured: Boolean(error.capture?.length === 1 &&
        receipt.raw.equals(raw) && receipt.status === status && receipt.transport_eof &&
        receipt.automatic_retry === false) };
    }
    assert.equal(attempts, 1);
    observations[mode+'/'+key] = result;
  }
}
console.log(JSON.stringify(observations, null, 2));
