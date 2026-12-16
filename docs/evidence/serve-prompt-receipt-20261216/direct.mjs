import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const [folder, saved] = process.argv.slice(2);
const reader = await import(pathToFileURL(resolve(folder, 'stream_client.mjs')));
const frames = readFileSync(resolve(saved,'background-tool.wire'),'utf8').split('\r\n')
  .filter(line => line.startsWith('data:')).map(line => JSON.parse(line.slice(5)));
const source = JSON.parse(readFileSync(resolve(saved,'background-tool.request.json'))).request;
const pinned = {...source, prompt: {...source.prompt, version: '1'}};
const out = {};
for (const name of ['valid','different_id','different_version','no_version','missing','variables']) {
  const values = structuredClone(frames);
  const snapshot = values.at(-1).response;
  if (name === 'different_id') snapshot.prompt.id = 'prompt_other';
  if (name === 'different_version') snapshot.prompt.version = '2';
  if (name === 'no_version') delete snapshot.prompt.version;
  if (name === 'missing') delete snapshot.prompt;
  if (name === 'variables') snapshot.prompt.variables = { k:'other' };
  const result = {};
  for (const mode of ['direct','stream','lookup']) {
    try {
      const reply = mode === 'direct' ? snapshot : mode === 'lookup'
        ? await reader.readResponseTerminal(values.slice(0,-1), { request: source, retrieveStored: () => snapshot })
        : await reader.readResponseTerminal(values, { request: source });
      result[mode] = reader.responseClientCalls(reply, { request: mode === 'direct' ? pinned : source })
        .map(x => x.name);
    } catch (err) {
      assert.ok(err instanceof reader.ResponseStreamProtocolError && err.message.includes('prompt'), err);
      result[mode] = 'rejected';
    }
  }
  out[name] = result;
}
process.stdout.write(JSON.stringify(out));
