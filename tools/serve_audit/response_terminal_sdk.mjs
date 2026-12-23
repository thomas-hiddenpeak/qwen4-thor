import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const request = JSON.parse(readFileSync(0, 'utf8'));
const reader = pathToFileURL(request.reader);
const { readResponseTerminal, ResponseStreamCursor, ResponseStreamError } = await import(reader);
const { default: OpenAI } = await import(pathToFileURL(join(request.package, 'index.mjs')));
const { version } = JSON.parse(readFileSync(join(request.package, 'package.json'), 'utf8'));
const client = new OpenAI({ apiKey: 'local-replay', baseURL: request.base, maxRetries: 0, timeout: 10000 });
const modes = {};
const position = cursor => ({ response_id: cursor.response_id, sequence_number: cursor.sequence_number });
for (const mode of ['create', 'stream']) {
  const results = {};
  for (const name of request.cases) {
    const cursor = request.recovery ? new ResponseStreamCursor() : undefined;
    try {
      const params = { model: 'thor-replay', input: name };
      const stream = mode === 'create' ? await client.responses.create({ ...params, stream: true })
        : client.responses.stream(params);
      results[name] = { kind: 'resource', resource: await readResponseTerminal(stream, { cursor }) };
    } catch (error) {
      if (request.recovery && name === 'interrupted') {
        if (!(error instanceof TypeError || error.constructor === OpenAI.OpenAIError
            || error instanceof OpenAI.APIConnectionError)) throw error;
        const checkpoint = position(cursor);
        const rest = await client.responses.retrieve(cursor.response_id, { stream: true, starting_after: cursor.sequence_number });
        const resource = await readResponseTerminal(rest, { cursor });
        results[name] = { kind: 'resumed', error: error.constructor.name, checkpoint, final: position(cursor), resource };
        continue;
      }
      if (!(error instanceof ResponseStreamError || error instanceof OpenAI.APIError)) throw error;
      results[name] = { kind: error instanceof ResponseStreamError ? 'event_error' : 'sdk_error',
        message: error.message, code: error.code, param: error.param ?? null,
        response_id: error.response_id ?? null, sequence_number: error.sequence_number ?? null };
      if (cursor) results[name].checkpoint = position(cursor);
    }
  }
  modes[mode] = results;
}
process.stdout.write(JSON.stringify({ sdk: 'node-' + version, modes,
  reader_sha256: createHash('sha256').update(readFileSync(reader)).digest('hex') }));
