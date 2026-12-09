import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const request = JSON.parse(readFileSync(0, 'utf8'));
const reader = pathToFileURL(request.reader);
const { readResponseTerminal, ResponseStreamError } = await import(reader);
const { default: OpenAI } = await import(pathToFileURL(join(request.package, 'index.mjs')));
const { version } = JSON.parse(readFileSync(join(request.package, 'package.json'), 'utf8'));
const client = new OpenAI({ apiKey: 'local-replay', baseURL: request.base, maxRetries: 0, timeout: 10000 });
const modes = {};
for (const mode of ['create', 'stream']) {
  const results = {};
  for (const name of request.cases) {
    try {
      const params = { model: 'thor-replay', input: name };
      const stream = mode === 'create' ? await client.responses.create({ ...params, stream: true })
        : client.responses.stream(params);
      results[name] = { kind: 'resource', resource: await readResponseTerminal(stream) };
    } catch (error) {
      if (!(error instanceof ResponseStreamError || error instanceof OpenAI.APIError)) throw error;
      results[name] = { kind: error instanceof ResponseStreamError ? 'event_error' : 'sdk_error',
        message: error.message, code: error.code, param: error.param ?? null,
        response_id: error.response_id ?? null, sequence_number: error.sequence_number ?? null };
    }
  }
  modes[mode] = results;
}
process.stdout.write(JSON.stringify({ sdk: 'node-' + version, modes,
  reader_sha256: createHash('sha256').update(readFileSync(reader)).digest('hex') }));
