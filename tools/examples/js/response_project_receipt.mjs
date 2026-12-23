/** Node SDK transport for the shared project query. Requires this source
 * checkout and its Python 3 store. There is no listening helper service. */
import { spawn } from 'node:child_process';
import { resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';
import { ResponsePending } from '../../serve_responses/stream_client.mjs';

const worker = fileURLToPath(new URL('./response_project_store.py', import.meta.url));

const lookupErrors = Object.freeze({
  lookup_busy: 'release lookup already in progress',
  lookup_no_proof: 'no final release proof available locally',
  lookup_unresolved: 'inspect unresolved release lookup',
  lookup_refused: 'release lookup refused',
  lookup_no_call: 'release lookup ended without a tool call',
  lookup_mismatch: 'answer does not match the pinned publication',
  lookup_invalid: 'invalid release lookup or receipt',
  lookup_remote: 'release lookup received an in-band service error',
  lookup_failed: 'local release lookup failed',
});

export class ReleaseLookupError extends Error {
  constructor(code) {
    if (typeof code !== 'string' || !Object.hasOwn(lookupErrors, code)) code = 'lookup_failed';
    super(lookupErrors[code]);
    this.name = 'ReleaseLookupError';
    this.code = code;
  }
}

function checkDefaults(client) {
  // The SDK can retain the last resolved key even for a rotating provider.
  if (typeof client._options?.apiKey === 'function' || client._provider != null) {
    throw new TypeError('Expected a static SDK credential');
  }
  const headers = client._options?.defaultHeaders ?? {};
  let names;
  if (headers.values instanceof Headers && headers.nulls instanceof Set) {
    // SDK-normalized environment defaults, including explicit deletions.
    names = [...headers.values.keys(), ...headers.nulls];
  } else if (headers instanceof Headers || Array.isArray(headers)) {
    names = Array.from(headers, pair => pair[0]);
  } else if (headers[Symbol.iterator]) {
    throw new TypeError('Expected reusable SDK default headers');
  } else {
    names = Object.keys(headers);
  }
  const reserved = new Set(['authorization', 'api-key', 'x-api-key', 'host', 'idempotency-key',
    'openai-organization', 'openai-project', 'openai-beta', 'x-stainless-retry-count']);
  if (names.some(name => reserved.has(name.toLowerCase()))) {
    throw new TypeError('Unexpected identity or routing header on release lookup');
  }
}

function identity(client, path) {
  checkDefaults(client);
  const { apiKey, baseURL, organization, project, fetchOptions = {} } = client;
  if (typeof baseURL !== 'string' || /[?#]/.test(baseURL) ||
      /[?#]/.test(client.buildURL(path, {})) || typeof apiKey !== 'string' || !apiKey ||
      client._workloadIdentityAuth != null ||
      ['method', 'headers', 'body', 'signal'].some(k => Object.hasOwn(fetchOptions, k))) {
    throw new TypeError('Expected a static SDK credential and an unmodified request target');
  }
  // Python stores the SDK base_url with one trailing slash.
  return { base_url: baseURL.endsWith('/') ? baseURL : baseURL + '/', api_key: apiKey,
    organization: organization ?? null, project: project ?? null };
}

// Keep checking the caller's identity before each exchange, but send from
// a private client. SDKs merge fetchOptions after awaiting authentication.
function lookupClient(original, command) {
  if (typeof original.buildHeaders !== 'function') return original;
  const defaults = original._options?.defaultHeaders;
  let defaultHeaders;
  if (defaults instanceof Headers) defaultHeaders = new Headers(defaults);
  else if (Array.isArray(defaults)) defaultHeaders = defaults.map(([k,v]) => [k,v]);
  else if (defaults) {
    defaultHeaders = {...defaults};
    if (defaults.values instanceof Headers) defaultHeaders.values = new Headers(defaults.values);
    if (defaults.nulls instanceof Set) defaultHeaders.nulls = new Set(defaults.nulls);
  }
  // The original query is checked again before each exchange. An in-flight
  // request must not inherit later changes to the caller's query object.
  const client = original.withOptions({maxRetries:0, defaultHeaders, defaultQuery:{},
    fetchOptions:{...original.fetchOptions}});
  const binding = command.chat ? chatIdentity(client) : identity(client, '/responses');
  if (client === original || JSON.stringify(binding) !== JSON.stringify(command.identity)) {
    throw new TypeError('Expected a private client with the original lookup identity');
  }
  return client;
}

function checkResponses(original, client, binding, path = '/responses') {
  if (JSON.stringify(identity(original, path)) !== JSON.stringify(binding) ||
      JSON.stringify(identity(client, path)) !== JSON.stringify(binding)) {
    throw new Error('SDK scope changed during release lookup');
  }
}

function request(original, client, binding, beta, { id, options }, signal) {
  checkResponses(original, client, binding, id ? '/responses/' + id : '/responses');
  const named = beta && client.beta?.responses;
  const api = named || client.responses;
  const query = beta && !named ? { beta: 'true' } : undefined;
  const config = { maxRetries: 0, signal, fetchOptions: { redirect: 'error' } };
  // The SDK owns authentication and HTTP. Keep wire JSON and SSE intact
  // until the same strict checker as the Python client has seen the bytes.
  const result = id ? api.retrieve(id, query ?? {}, config) :
    api.create(options.extra_body, { ...config, headers: options.extra_headers, query });
  return result.asResponse();
}

function chatIdentity(client) {
  const path = '/chat/completions';
  const binding = identity(client, path);
  // The original ChatClient operation does not bind SDK organizations
  // or projects. Do not silently drop either when switching clients.
  if (binding.organization !== null || binding.project !== null ||
      !binding.base_url.endsWith('/v1/') ||
      String(client.buildURL(path, {})) !== binding.base_url.slice(0, -1) + path) {
    throw new TypeError('Expected a /v1 Chat endpoint and an unscoped static key');
  }
  return binding;
}

async function transfer(response, exchange, signal) {
  if (!response.body) {
    signal?.throwIfAborted();
    throw new ReleaseLookupError('lookup_invalid');
  }
  const reader = response.body.getReader();
  const cancel = () => { reader.cancel().catch(() => {}); };
  signal?.addEventListener('abort', cancel, { once: true });
  try {
    signal?.throwIfAborted();
    if (response.redirected) throw new ReleaseLookupError('lookup_invalid');
    let ack = await exchange({ status_code: response.status,
      headers: Object.fromEntries(response.headers) });
    while (ack.ready === true) {
      signal?.throwIfAborted();
      const { value, done } = await reader.read();
      signal?.throwIfAborted();
      if (done) return await exchange({ end: true });
      for (let offset = 0; offset < value.length; offset += 32768) {
        const chunk = Buffer.from(value.subarray(offset, offset + 32768));
        ack = await exchange({ chunk: chunk.toString('base64') });
        if (ack.ready !== true) throw new Error('Unexpected release lookup acknowledgement');
      }
    }
    throw new Error('Missing release lookup acknowledgement');
  } finally {
    signal?.removeEventListener('abort', cancel);
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

async function drive(client, command, signal) {
  function checkScope() {
    if (!command.chat) return checkResponses(client, sender, command.identity);
    if (JSON.stringify(chatIdentity(client)) !== JSON.stringify(command.identity)) {
      throw new Error('SDK scope changed during Chat lookup');
    }
  }
  signal?.throwIfAborted();
  const sender = lookupClient(client, command);
  const first = JSON.stringify(command) + '\n';
  if (Buffer.byteLength(first) > 1024 * 1024) throw new RangeError('Oversized release settings');
  const child = spawn('python3', ['-IB', worker], {
    stdio: ['pipe', 'pipe', 'ignore'], env: { PATH: process.env.PATH, PYTHONUTF8: '1' },
  });
  let failure;
  const closed = new Promise(resolve => child.once('close', resolve));
  child.on('error', error => { failure = error; });
  child.stdin.on('error', error => { failure = error; });
  const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
  async function exchange(packet) {
    signal?.throwIfAborted();
    // A chunk can pin an ID. EOF can claim a tool read or publish a receipt.
    if (!command.chat || packet?.end) checkScope();
    child.stdin.write(packet ? JSON.stringify(packet) + '\n' : first);
    const { value, done } = await lines.next();
    signal?.throwIfAborted();
    if (done) throw failure ?? new Error('Project store stopped before acknowledgement');
    const item = JSON.parse(value);
    if (item.error) throw new ReleaseLookupError(item.code);
    if (item.pending) throw new ResponsePending(item.pending.id, item.pending.status);
    return item;
  }
  let proof, pending;
  try {
    let item = await exchange();
    while (item.request) {
      signal?.throwIfAborted();
      if (command.chat) {
        checkScope();
        const { body, key, timeout } = item.request;
        const timer = AbortSignal.timeout(timeout * 1000);
        const stop = signal ? AbortSignal.any([signal, timer]) : timer;
        const response = await sender.chat.completions.create(body, {
          headers: { 'Idempotency-Key': key }, maxRetries: 0,
          signal: stop, fetchOptions: { redirect: 'error' },
        }).asResponse();
        item = await transfer(response, exchange, stop);
      } else {
        const response = await request(client, sender, command.identity, command.settings.beta,
          item.request, signal);
        item = await transfer(response, exchange, signal);
      }
    }
    if (!Number.isSafeInteger(item.proof?.publication_revision)) {
      throw new Error('Expected an exact publication revision');
    }
    proof = item.proof;
  } catch (error) {
    if (!(error instanceof ResponsePending)) throw error;
    pending = error;
  } finally {
    // EOF abandons a partial request without signalling clean HTTP end.
    // Wait until any in-flight local commit has released the writer lock.
    child.stdin.end();
    await closed;
    signal?.throwIfAborted();
  }
  // Even a local reopen waits for the worker to release the writer lock.
  checkScope();
  if (pending) throw pending;
  return proof;
}

export class ChatReleaseLookup {
  constructor(directory, client, { tenant, model, record, sha256, structured = false }) {
    if (typeof structured !== 'boolean') throw new TypeError('Expected a boolean Chat selector');
    this.directory = resolve(directory);
    this.client = client;
    this.settings = Object.freeze({ tenant, model, record, sha256, structured });
  }

  start(options) { return this.#run(true, options); }
  resume(options) { return this.#run(false, options); }

  async #run(start, { capabilities = null, signal } = {}) {
    return drive(this.client, { chat: true, start, capabilities, directory: this.directory,
      identity: chatIdentity(this.client), settings: this.settings }, signal);
  }
}

export class ResponsesReleaseLookup {
  constructor(directory, client, { tenant, model, record, sha256, beta = false, structured = false }) {
    if (typeof beta !== 'boolean' || typeof structured !== 'boolean') {
      throw new TypeError('Expected boolean Responses selectors');
    }
    this.directory = resolve(directory);
    this.client = client;
    this.settings = Object.freeze({ tenant, model, record, sha256, beta, structured });
  }

  start(options) { return this.#run(true, options); }
  resume(options) { return this.#run(false, options); }

  async #run(start, { capabilities = null, signal } = {}) {
    return drive(this.client, { start, capabilities, directory: this.directory,
      identity: identity(this.client, '/responses'), settings: this.settings }, signal);
  }
}
