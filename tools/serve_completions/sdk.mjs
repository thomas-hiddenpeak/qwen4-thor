// Official pinned SDK bridge; one request, no retries, bounded wire capture.
import { singleWriteClient } from '../serve_responses/write_client.mjs';
import { readCompletion } from './client.mjs';
export { combineChunks } from './client.mjs';
import { loadSdk } from '../serve_protocol/sdk.mjs';

const requireValue = (condition, message) => {
  if (!condition) throw new Error(message);
};

export async function execute(input) {
  const { OpenAI, version } = loadSdk(input.sdk_directory ?? process.env.Q4T_NODE_SDK_DIR);
  const request = structuredClone(input.request);
  let reply;
  const wire = [];
  const captures = [];
  const controller = new AbortController();
  let bytes = 0;
  const timeout = setTimeout(() => controller.abort(), input.timeout_ms ?? 120000);
  const exchanges = [];
  const client = new OpenAI({ baseURL: input.base_url, apiKey: input.api_key ?? 'local',
    maxRetries: 0, timeout: input.timeout_ms ?? 120000,
    fetch: async (url, options) => {
      exchanges.push({ url: String(url), method: options.method, body: options.body });
      requireValue(exchanges.length === 1, 'SDK attempted to replay request');
      const response = await fetch(url, { ...options, redirect: 'error' });
      reply = response;
      const reader = response.clone().body?.getReader();
      const capture = (async () => {
        if (!reader) return;
        try {
          for (;;) {
            const part = await reader.read();
            if (part.done) break;
            bytes += part.value.length;
            requireValue(bytes <= 32 * 1024 * 1024, 'wire capture limit');
            wire.push(Buffer.from(part.value));
          }
        } catch (error) {
          controller.abort();
          throw error;
        } finally { reader.releaseLock(); }
      })();
      capture.catch(() => {}); // Join below even when the SDK rejects early.
      captures.push(capture);
      return response;
    } });
  let result, chunks, error;
  try {
    const options = { signal: controller.signal };
    if (input.action === 'completion') {
      const value = await singleWriteClient(client).completions.create(request, options);
      if (request.stream) {
        chunks = [];
        for await (const chunk of value) chunks.push(chunk);
      } else result = value;
    } else if (input.action === 'models') {
      result = await client.models.list(options);
      result = { object: 'list', data: result.data };
    } else if (input.action === 'retrieve') {
      result = await client.models.retrieve(input.model, options);
    } else if (input.action === 'delete') {
      result = await client.models.delete(input.model, options);
    } else throw new Error('unknown action');
  } catch (problem) {
    error = { class: problem.constructor.name, message: problem.message,
      status: problem.status, code: problem.code, param: problem.param };
  }
  try {
    await Promise.all(captures);
    if (input.action === 'completion' && !error) {
      requireValue((chunks ?? result) !== undefined, 'missing SDK result');
      result = await readCompletion(reply, request, Buffer.concat(wire), chunks ?? result);
    }
    requireValue(exchanges.length === 1, 'SDK made more than one request');
  } catch (problem) {
    error ??= { class: problem.constructor.name, message: problem.message };
  } finally { clearTimeout(timeout); }
  return { ok: !error, result: error ? undefined : result, chunks, error, sdk_version: version,
    exchanges, wire_base64: Buffer.concat(wire).toString('base64') };
}
