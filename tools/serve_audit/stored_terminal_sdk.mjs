import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const plan = JSON.parse(readFileSync(0, 'utf8'));
const { default: OpenAI } = await import(pathToFileURL(join(plan.sdk, 'index.mjs')));
const { readResponseTerminal, ResponseStreamCursor } = await import(pathToFileURL(plan.reader));
const client = new OpenAI({ apiKey: 'loopback', baseURL: plan.base, maxRetries: 0, timeout: 12000,
  defaultHeaders: { 'X-Test-Mode': 'async' } });
const results = {};
for (const [name, { id, after }] of Object.entries(plan.cases)) {
  const cursor = new ResponseStreamCursor(id, after);
  const options = { headers: { 'X-Test-Case': name } };
  const calls = [];
  let resource = null;
  let error = null;
  try {
    const events = await client.responses.retrieve(id, { stream: true, include_obfuscation: false, starting_after: after ?? undefined }, options);
    resource = await readResponseTerminal(events, { cursor, retrieveStored: identifier => {
      calls.push(identifier);
      return client.responses.retrieve(identifier, {}, options);
    } });
  } catch (exc) {
    if (name !== 'lookup_404' || !(exc instanceof OpenAI.NotFoundError)) throw exc;
    assert.equal(exc.status, 404);
    error = exc.constructor.name;
  }
  results[name] = { id: cursor.response_id, sequence: cursor.sequence_number, lookup_ids: calls, resource, error };
}
const { version } = JSON.parse(readFileSync(join(plan.sdk, 'package.json')));
process.stdout.write(JSON.stringify({ version, modes: { async: results } }));
