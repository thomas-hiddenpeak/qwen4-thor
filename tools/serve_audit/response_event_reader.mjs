// Consume retained SSE with the selected, unmodified Node SDK.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const plan = JSON.parse(readFileSync(0, 'utf8'));
const { default: OpenAI } = await import(pathToFileURL(join(plan.package, 'index.mjs')));
const { version } = JSON.parse(readFileSync(join(plan.package, 'package.json'), 'utf8'));
const client = new OpenAI({ apiKey: 'local-replay', baseURL: plan.base, maxRetries: 0 });
const cases = {};
for (const name of plan.cases) {
  const events = [];
  let error = null;
  try {
    const stream = await client.responses.create({ model: 'thor-replay', input: name, stream: true });
    for await (const value of stream) events.push({ value });
  } catch (err) {
    if (!(err instanceof OpenAI.APIError)) throw err;
    error = { api_error: true, class: err.constructor.name, code: err.code ?? null,
              message: err.message };
  }
  cases[name] = { events, error };
}
process.stdout.write(JSON.stringify({ sdk: 'node-' + version, cases }));
