// The embedded selector is part of the named beta resource path.
function betaWrite(method, path, query) {
  if (query != null && (typeof query !== 'object' || Object.keys(query).length)) return false;
  return method === 'DELETE' ? /^\/responses\/resp_[A-Za-z0-9_-]{1,123}\?beta=true$/.test(path) :
    method === 'POST' && /^\/responses(?:\/compact|\/input_tokens|\/resp_[A-Za-z0-9_-]{1,123}\/cancel)?\?beta=true$/.test(path);
}

// Check the original identifier, before a transport normalizes the URL.
function checkResponseTarget(method, path, relative) {
  const raw = path.split('?', 1)[0];
  if (![raw, relative].some(p => /^\/(?:v1\/)?responses(?:\/|$)/.test(p))) return;
  if (method === 'DELETE') {
    if (!/^\/(?:v1\/)?responses\/resp_[A-Za-z0-9_-]{1,123}$/.test(raw)) throw new TypeError('Invalid response ID');
  } else if (method === 'POST' && (raw.endsWith('/cancel') || /\/cancel\/?$/.test(relative))) {
    if (!/^\/(?:v1\/)?responses\/resp_[A-Za-z0-9_-]{1,123}\/cancel$/.test(raw)) throw new TypeError('Invalid response ID');
  }
}

function noAuthReplay(client, opts) {
  if (client._workloadIdentityAuth == null) return opts;
  return {...opts, __metadata:{...opts.__metadata, workloadIdentityTokenRefreshed:true}};
}

// The reader and the write helper also ship independently. Do not consume
// one-shot defaults to inspect them or change the caller's client.
function explicitHeaders(client, forbidden) {
  const defaults = client._options?.defaultHeaders;
  if (!defaults) return true;
  let names;
  if (defaults instanceof Headers || defaults instanceof Map) names = [...defaults.keys(), ...Object.keys(defaults)];
  else if (Array.isArray(defaults)) names = defaults.map(row => row[0]);
  else if (typeof defaults[Symbol.iterator] === 'function') return false;
  else {
    names = Object.keys(defaults);
    // The SDK can merge environment headers into a nullable header set.
    if (defaults.values instanceof Headers) {
      names.push(...defaults.values.keys());
      if (defaults.nulls instanceof Set) names.push(...defaults.nulls);
    }
  }
  return names.every(name => typeof name === 'string' && !forbidden.includes(name.toLowerCase()));
}

// All three helpers are distributed separately. Only instrument a private
// SDK instance. Check the final headers after asynchronous authentication.
function guardOperationHeaders(scoped) {
  function checkDefaults() {
    if (!explicitHeaders(scoped, ['idempotency-key', 'x-stainless-retry-count'])) {
      throw new TypeError('Remove default operation headers before writing');
    }
  }
  checkDefaults();
  if (typeof scoped.buildHeaders === 'function') {
    const build = scoped.buildHeaders.bind(scoped);
    scoped.buildHeaders = async args => {
      // The SDK also accepts a nullable header set for generated methods.
      const supplied = args.options.headers ?? {};
      const fields = supplied.values instanceof Headers ? supplied.values : supplied;
      const pairs = fields instanceof Headers || fields instanceof Map || Array.isArray(fields)
        ? [...fields] : Object.entries(fields);
      const keys = pairs.filter(([name]) => name.toLowerCase() === 'idempotency-key')
        .flatMap(([,value]) => value ?? []);
      const headers = await build(args);
      checkDefaults();
      if (headers.get('x-stainless-retry-count') !== '0' ||
          keys.length > 1 || headers.get('idempotency-key') !== (keys[0] ?? null)) {
        throw new TypeError('Unexpected SDK operation headers');
      }
      return headers;
    };
  }
  return scoped;
}

function checkResponseHeaders(client) {
  if (!explicitHeaders(client, ['openai-beta'])) {
    throw new TypeError('Remove the default OpenAI-Beta header before using Responses');
  }
  copyDefaultHeaders(client);
}

function copyDefaultHeaders(client) {
  // Only touch the disposable client. The caller can update shared defaults
  // while the SDK awaits credentials. Keep SDK-specific header representations.
  const defaults = client._options?.defaultHeaders;
  if (!defaults) return;
  // HeadersLike also permits an array of values for one field.
  const value = v => Array.isArray(v) ? [...v] : v;
  let copy;
  if (defaults instanceof Headers) copy = new Headers(defaults);
  else if (defaults instanceof Map) copy = Object.assign(new Map([...defaults].map(([k,v]) => [k,value(v)])), defaults);
  else if (Array.isArray(defaults)) copy = defaults.map(([k,v]) => [k,value(v)]);
  else {
    copy = {...defaults};
    for (const k of Object.keys(copy)) copy[k] = value(copy[k]);
    if (copy.values instanceof Headers) copy.values = new Headers(copy.values);
    if (copy.nulls instanceof Set) copy.nulls = new Set(copy.nulls);
  }
  client._options = {...client._options, defaultHeaders:copy};
}

// These readers and the writer ship independently. SDK 6 copies a cached
// key over a provider. SDK 7 copies the original key over a rotated one.
function requestCopyOptions(client) {
  const options = {maxRetries:0};
  const initial = client._options?.apiKey;
  if (typeof initial === 'function') options.apiKey = initial;
  else if (typeof initial === 'string' && !client._options.workloadIdentity && !client._provider) {
    const current = client.apiKey;
    if (typeof current !== 'string' || !current) throw new TypeError('Expected a current SDK API key');
    options.apiKey = current;
  }
  return options;
}

const pinnedDefaults = Symbol('pinned operation defaults');

// Internal to the file and tool readers. Only use a private SDK copy.
export function pinOperationDefaults(client, scoped) {
  if (!scoped || scoped === client) throw new TypeError('Expected a private SDK copy');
  // withOptions may merge fresh environment headers into each SDK copy.
  // Even an absent header or project is part of the operation's settings.
  if (client._options) {
    scoped._options = {...scoped._options, defaultHeaders:client._options.defaultHeaders};
  }
  for (const name of ['project','organization']) {
    if (name in client) scoped[name] = client[name];
  }
  if (!explicitHeaders(scoped, [])) throw new TypeError('Expected reusable SDK headers');
  copyDefaultHeaders(scoped);
  scoped[pinnedDefaults] = true;
}

function singleRequestClient(client, pin = false) {
  const scoped = client.withOptions(requestCopyOptions(client));
  if (scoped === client || typeof scoped.request !== 'function' ||
      typeof scoped.buildURL !== 'function') {
    throw new TypeError('Expected a private SDK request client');
  }
  if (pin || client[pinnedDefaults]) pinOperationDefaults(client, scoped);
  if (/[?#]/.test(scoped.baseURL) || /[?#]/.test(scoped.buildURL('/', {}))) {
    throw new TypeError('Unexpected SDK query');
  }
  // An initially empty query can change during multipart or key resolution.
  if (scoped._options?.defaultQuery) scoped._options = {...scoped._options, defaultQuery:{}};
  // Both SDKs merge fetchOptions after building headers. Copy first so
  // pending auth or multipart work cannot observe later caller changes.
  scoped.fetchOptions = {...scoped.fetchOptions};
  checkFetchOptions(scoped.fetchOptions);
  // The supported SDKs budget a workload-identity 401 replay separately
  // from maxRetries. Consume it on the disposable copy, preserving the
  // original request metadata and the caller's authentication settings.
  if (scoped._workloadIdentityAuth != null) {
    const request = scoped.request.bind(scoped);
    scoped.request = input => request(Promise.resolve(input).then(opts => noAuthReplay(scoped, opts)), 0);
  }
  return scoped;
}

// Hold the SDK settings used for the first request across every metadata and
// content read. Keep the original provider for per-request authentication.
export function fileOperationClient(client) {
  return singleRequestClient(client, true);
}

/** Use one generated SDK write with retries and redirect following disabled.
 * Keep the original client for reads. If the reply is lost, reconcile before
 * submitting another write. Only the disposable view is consumed.
 */
export function singleWriteClient(client) {
  const scoped = singleRequestClient(client);
  const request = scoped.request.bind(scoped);
  // A fresh SDK copy would discard the request guard.
  scoped.withOptions = () => {
    throw new TypeError('Configure options before creating a single-write client');
  };
  let used = false;
  const guard = options => {
    const reused = used;
    used = true;
    // SDK options may be a promise (including multipart preparation). Return
    // the original APIPromise so callers retain asResponse() and withResponse().
    return Promise.resolve(options).then(opts => {
      if (reused) throw new TypeError('Single-write client already used');
      const method = String(opts.method).toUpperCase();
      if (!['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
        throw new TypeError('Expected an SDK write');
      }
      if (typeof opts.path !== 'string' || !opts.path.startsWith('/') ||
          opts.path.startsWith('//') || (opts.path.includes('?') && !betaWrite(method, opts.path, opts.query)) ||
          /[#\\]/.test(opts.path)) {
        throw new TypeError('Expected a relative SDK resource path');
      }
      // Normalize dot segments and ignore the hostname and gateway prefix.
      const relative = new URL(opts.path, 'https://sdk.invalid').pathname;
      checkResponseTarget(method, opts.path, relative);
      const actual = new URL(scoped.buildURL(opts.path, {}), 'https://sdk.invalid').pathname;
      const version = actual.lastIndexOf('/v1/');
      if (/^\/(?:v1\/)?responses(?:\/|$)/.test(relative) ||
          (version >= 0 && /^responses(?:\/|$)/.test(actual.slice(version + 4)))) {
        checkResponseHeaders(scoped);
      }
      guardOperationHeaders(scoped);
      const fetchOptions = {...opts.fetchOptions, redirect: 'error'};
      checkFetchOptions(fetchOptions);
      return {...opts, maxRetries: 0, fetchOptions};
    });
  };
  scoped.request = options => request(guard(options), 0);
  // Vector search is a POST routed through the SDK's page API. This
  // entry calls makeRequest directly, bypassing the normal request hook.
  if (typeof scoped.requestAPIList === 'function') {
    const list = scoped.requestAPIList.bind(scoped);
    scoped.requestAPIList = (page, options) =>
      list(page, guard(options).then(opts => noAuthReplay(scoped, opts)));
  }
  return scoped;
}

// These Fetch options would overwrite the SDK serialization or caller abort.
function checkFetchOptions(options = {}) {
  if (['method', 'headers', 'body', 'signal'].some(k => Object.hasOwn(options, k))) {
    throw new TypeError('Unexpected SDK fetch override');
  }
}

const batchEndpoints = [
  '/v1/responses', '/v1/chat/completions', '/v1/completions', '/v1/embeddings',
  '/v1/moderations', '/v1/images/generations', '/v1/images/edits', '/v1/videos',
];
const terminalStates = ['completed', 'cancelled', 'expired', 'failed'];
const record = v => v !== null && typeof v === 'object' &&
  [null, Object.prototype].includes(Object.getPrototypeOf(v));
const count = (v, max = Number.MAX_SAFE_INTEGER) => Number.isSafeInteger(v) && v >= 0 && v <= max;
const text = (v, max) => typeof v === 'string' && v.length <= 2 * max &&
  !/[\uD800-\uDFFF]/u.test(v) && Array.from(v).length <= max;

function batchLookup(request, key, capabilities) {
  const service = capabilities?.batches;
  const info = service?.creation_receipt;
  if (service?.endpoint !== '/v1/batches' || info?.header !== 'Idempotency-Key' ||
      info.lookup_field !== 'q4t_replay_only' || info.lookup_value !== true || info.retention_seconds !== 86400 ||
      info.match !== 'same_client_key_target_and_body' || info.replay !== 'current_resource' ||
      info.missing_receipt !== 'stored_write_outcome_unknown') {
    throw new TypeError('Batch creation lookup is unavailable');
  }
  if (typeof key !== 'string' || !/^[!-+\--~]{1,255}$/.test(key) ||
      !record(request) || Object.hasOwn(request, 'q4t_replay_only')) {
    throw new TypeError('Invalid Batch lookup');
  }
  return {...batchRequest(request), q4t_replay_only: true};
}

function batchRequest(request) {
  if (!record(request)) throw new TypeError('Invalid original Batch body');
  // Copy wire fields only. No caller-defined toJSON can remove the marker.
  const body = {...request};
  if (Object.keys(body).some(k => !['input_file_id', 'endpoint', 'completion_window',
      'metadata', 'output_expires_after'].includes(k)) || typeof body.input_file_id !== 'string' ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(body.input_file_id) || !batchEndpoints.includes(body.endpoint) ||
      body.completion_window !== '24h') throw new TypeError('Invalid original Batch body');
  if (Object.hasOwn(body, 'metadata') && body.metadata !== null) {
    if (!record(body.metadata)) throw new TypeError('Invalid Batch metadata');
    const entries = Object.entries(body.metadata);
    if (entries.length > 16 || entries.some(([k, v]) => !text(k, 64) || !text(v, 512))) {
      throw new TypeError('Invalid Batch metadata');
    }
    body.metadata = Object.fromEntries(entries);
  }
  if (Object.hasOwn(body, 'output_expires_after')) {
    const raw = body.output_expires_after;
    const expiry = {...raw};
    if (!record(raw) || Object.keys(expiry).length !== 2 || expiry.anchor !== 'created_at' ||
        !count(expiry.seconds, 2592000) || expiry.seconds < 3600) throw new TypeError('Invalid Batch file expiry');
    body.output_expires_after = expiry;
  }
  return body;
}

function batchUsage(usage) {
  if (!record(usage)) return false;
  const {input_tokens: incoming, output_tokens: outgoing, total_tokens: total} = usage;
  return count(incoming) && count(outgoing) && count(total) && total === incoming + outgoing &&
    count(usage.input_tokens_details?.cached_tokens, incoming) &&
    count(usage.output_tokens_details?.reasoning_tokens, outgoing);
}

function batchReceipt(value, body) {
  const invalid = () => { throw new TypeError('Inconsistent Batch creation receipt'); };
  if (!record(value) || value.object !== 'batch' || typeof value.id !== 'string' ||
      !/^batch_[0-9a-f]{32}$/.test(value.id) ||
      ['input_file_id', 'endpoint', 'completion_window'].some(k => value[k] !== body[k]) ||
      !count(value.created_at) || !value.created_at || !count(value.expires_at) ||
      value.expires_at !== value.created_at + 86400) invalid();
  const metadata = body.metadata ?? null;
  if (metadata === null ? value.metadata !== null :
      !record(value.metadata) || Object.keys(metadata).length !== Object.keys(value.metadata).length ||
      Object.keys(metadata).some(k => !Object.hasOwn(value.metadata, k) || value.metadata[k] !== metadata[k])) invalid();
  const {request_counts: counts, status} = value;
  if (![...terminalStates, 'validating', 'in_progress', 'finalizing', 'cancelling'].includes(status) ||
      !record(counts) || Object.keys(counts).length !== 3 ||
      !['total','completed','failed'].every(k => count(counts[k], 50000))) invalid();
  const total = counts.total, done = counts.completed + counts.failed;
  const terminal = terminalStates.includes(status);
  if (done > total || (terminal && done !== total) || (status === 'validating' && total) ||
      (['in_progress','finalizing','completed'].includes(status) && !total) ||
      Object.hasOwn(value, 'model') !== Boolean(total) ||
      (total && (!text(value.model, 256) || !value.model ||
        new TextEncoder().encode(value.model).length > 256)) ||
      (Object.hasOwn(value, 'usage') && (!done || !batchUsage(value.usage)))) invalid();
  for (const phase of [...terminalStates, 'in_progress', 'finalizing', 'cancelling']) {
    const field = phase + '_at', present = Object.hasOwn(value, field);
    if (present && (!count(value[field]) || !value[field])) invalid();
    if (terminalStates.includes(phase) && present !== (phase === status)) invalid();
  }
  // Cancellation during finalization retains the first finalizing_at.
  const cancelling = Object.hasOwn(value, 'cancelling_at');
  const finishing = Object.hasOwn(value, 'finalizing_at');
  if (Object.hasOwn(value, 'in_progress_at') !== Boolean(total) ||
      (status === 'cancelling' && !total && finishing) ||
      (status !== 'cancelling' && finishing !== (status === 'finalizing' || (terminal && total > 0))) ||
      (['cancelling','cancelled'].includes(status) && !cancelling) ||
      (cancelling && !['cancelling','cancelled'].includes(status) &&
        !(total && ['finalizing','failed'].includes(status)))) invalid();
  if (status === 'failed') {
    const errors = value.errors;
    if (errors?.object !== 'list' || !Array.isArray(errors.data) || !errors.data.length ||
        errors.data.some(e => !record(e) || typeof e.code !== 'string' || typeof e.message !== 'string' ||
          (e.param != null && typeof e.param !== 'string') || (e.line != null && (!count(e.line) || !e.line)))) invalid();
    if (total && (errors.data.length !== 1 || errors.data[0].code !== 'batch_output_capacity_exceeded' ||
        errors.data[0].line == null || errors.data[0].line > total)) invalid();
  } else if (value.errors !== null) invalid();
  // A failed finalization can expose a prefix. A cancelled task may still
  // have completed rows, and therefore one or both output files.
  const seen = new Set([body.input_file_id]);
  for (const [field, lane] of [['output_file_id','completed'], ['error_file_id','failed']]) {
    const file = value[field];
    if (file === null) {
      if (terminal && status !== 'failed' && counts[lane]) invalid();
    } else {
      if (!terminal || !counts[lane] || typeof file !== 'string' ||
          !/^file_[0-9a-f]{32}$/.test(file) || seen.has(file)) invalid();
      seen.add(file);
    }
  }
  return value;
}

/** Check a raw Batch resource against the original creation request. */
export function validateBatchReceipt(value, request) {
  return batchReceipt(value, batchRequest(request));
}

/** Look up a lost creation response once, without re-uploading or resubmitting. */
export async function recoverBatchWrite(client, request, {key, capabilities, signal} = {}) {
  const body = batchLookup(request, key, capabilities);
  const requestOnce = singleWriteClient(client).post('/batches', {
    headers: {'Idempotency-Key': key}, body, signal,
  });
  const wire = await requestOnce.asResponse();
  const result = batchReceipt(await parseObject(wire), body);
  // Preserve the non-enumerable request ID previously added by the SDK.
  return Object.defineProperty(result, '_request_id', {
    value: wire.headers.get('x-request-id'), enumerable: false,
  });
}

const uploadPurposes = ['assistants', 'batch', 'fine-tune', 'vision', 'user_data', 'evals'];
// Use the same File contract for SDK readback and later offline indexing.
export function batchFileBytes(file, id, filename, ttl) {
  if (!count(file.created_at) || !file.created_at || !count(file.expires_at) ||
      file.expires_at - file.created_at !== ttl) {
    throw new TypeError('Inconsistent result File expiry');
  }
  if (file.object !== 'file' || file.id !== id || file.filename !== filename ||
      file.purpose !== 'batch_output' || file.status !== 'processed' ||
      !count(file.bytes, 8 * 2 ** 30) || !file.bytes) {
    throw new TypeError('Invalid result File metadata');
  }
  return file.bytes;
}

/** Read one job plus its result metadata. Do not fetch content or poll. */
export async function readBatchSnapshot(client, request, {batchId, signal}) {
  if (typeof batchId !== 'string' || !/^batch_[0-9a-f]{32}$/.test(batchId)) {
    throw new TypeError('Expected original Batch ID');
  }
  const body = batchRequest(request);
  const ttl = body.output_expires_after?.seconds ?? 2592000;
  const scoped = fileOperationClient(client);
  const raw = await getObject(scoped, '/batches/' + batchId, {}, signal);
  const batch = batchReceipt(raw, body);
  if (batch.id !== batchId) throw new TypeError('Unexpected Batch ID');
  const files = [];
  // A failed finalization can expose a partial prefix. Preserve only the
  // job and its diagnostics in that case.
  if (['completed','cancelled','expired'].includes(batch.status)) {
    for (const [lane, suffix] of [['output','_output.jsonl'], ['error','_errors.jsonl']]) {
      const id = batch[lane + '_file_id'];
      if (id == null) continue;
      const file = await getObject(scoped, '/files/' + id, {}, signal, uploadIntegerFields);
      batchFileBytes(file, id, batchId + suffix, ttl);
      files.push(file);
    }
  }
  return {batch, files};
}

const uploadIntegerFields = new Set(['bytes', 'created_at', 'expires_at']);
const uploadFields = ['id', 'object', 'bytes', 'filename', 'purpose', 'created_at', 'status'];
const uploadText = (v, limit) => text(v, limit) && v.length > 0 &&
  !v.includes('\0') && new TextEncoder().encode(v).length <= limit;

function uploadCapability(capabilities) {
  const service = capabilities?.uploads;
  const info = service?.creation_receipt;
  if (service?.profile !== 'q4t-uploads-v1' || service.endpoint !== '/v1/uploads' ||
      service.create !== true || info?.header !== 'Idempotency-Key' || info.retention_seconds !== 86400 ||
      info.lookup_query !== 'q4t_replay_only=true' || !Array.isArray(info.operations) ||
      info.operations.length !== 2 || info.operations[0] !== 'create' || info.operations[1] !== 'parts' ||
      info.replay !== 'current_upload_or_pending_part' ||
      info.missing_receipt !== 'stored_write_outcome_unknown') {
    throw new TypeError('Upload creation lookup is unavailable');
  }
  return service;
}

function uploadLookup(request, key, uploadId, capabilities) {
  uploadCapability(capabilities);
  if (typeof key !== 'string' || !/^[!-+\--~]{1,255}$/.test(key) || !record(request) ||
      (uploadId !== null && (typeof uploadId !== 'string' || !/^upload_[0-9a-f]{32}$/.test(uploadId)))) {
    throw new TypeError('Invalid Upload lookup');
  }
  return {...uploadSource(request), q4t_replay_only: true};
}

function uploadSource(request) {
  if (!record(request)) throw new TypeError('Invalid original Upload body');
  // Preserve the MIME spelling bound by the service. No caller-defined
  // serializer can remove the lookup flag or replace the expiry in flight.
  const body = {...request};
  if (Object.keys(body).some(k => !['bytes','filename','mime_type','purpose','expires_after'].includes(k)) ||
      !uploadPurposes.includes(body.purpose) || !count(body.bytes, body.purpose === 'batch' ? 200 * 2**20 : 2**33) ||
      !uploadText(body.filename, 1024) || !uploadText(body.mime_type, 255) ||
      (['batch', 'fine-tune'].includes(body.purpose) && !body.filename.endsWith('.jsonl'))) {
    throw new TypeError('Invalid original Upload body');
  }
  if (Object.hasOwn(body, 'expires_after')) {
    if (!record(body.expires_after)) throw new TypeError('Invalid Upload file expiry');
    const expiry = {...body.expires_after};
    if (Object.keys(expiry).length !== 2 || expiry.anchor !== 'created_at' ||
        !count(expiry.seconds, 2592000) || expiry.seconds < 3600) {
      throw new TypeError('Invalid Upload file expiry');
    }
    body.expires_after = expiry;
  }
  return body;
}

function uploadMetadata(row, body, kind, id, ...extra) {
  return record(row) && row.object === kind &&
    Object.keys(row).every(k => uploadFields.includes(k) || extra.includes(k)) &&
    typeof row.id === 'string' && id.test(row.id) && count(row.created_at) && row.created_at > 0 &&
    ['bytes', 'filename', 'purpose'].every(k => row[k] === body[k]);
}

function uploadReceipt(value, body, uploadId) {
  const invalid = new TypeError('Unexpected Upload receipt');
  if (!uploadMetadata(value, body, 'upload', /^upload_[0-9a-f]{32}$/, 'expires_at', 'file') ||
      (uploadId !== null && value.id !== uploadId) ||
      !count(value.expires_at) || value.expires_at !== value.created_at + 3600) throw invalid;
  if (value.status !== 'completed') {
    if (!['pending','cancelled','expired'].includes(value.status) || Object.hasOwn(value, 'file')) throw invalid;
    return value;
  }
  const created = processedFile(value.file, body).created_at;
  if (created < value.created_at || created >= value.expires_at) throw invalid;
  return value;
}

function processedFile(file, body, fileId = null) {
  const invalid = new TypeError('Unexpected processed File receipt');
  if (!uploadMetadata(file, body, 'file', /^file_[0-9a-f]{32}$/, 'expires_at') ||
      file.status !== 'processed' || (fileId !== null && file.id !== fileId)) throw invalid;
  // The file clock starts at assembly, independently of the upload deadline.
  const ttl = body.expires_after?.seconds ?? (body.purpose === 'batch' ? 2592000 : 0);
  if (ttl) {
    if (!count(file.expires_at) || file.expires_at !== file.created_at + ttl) throw invalid;
  } else if (Object.hasOwn(file, 'expires_at')) throw invalid;
  return file;
}

// This marker is private. Neither public File API accepts a missing or null digest.
const firstBatchDownload = Symbol();

async function downloadFile(client, fileId, {expectedBytes, sha256, maxBytes, signal}, collect) {
  if (typeof fileId !== 'string' || !/^file_[0-9a-f]{32}$/.test(fileId) ||
      !count(expectedBytes, 2**33) ||
      (sha256 !== firstBatchDownload && (typeof sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(sha256))) ||
      (collect && (!count(maxBytes) || maxBytes < expectedBytes))) {
    throw new TypeError('Expected original File ID, length, SHA-256 and sufficient budget');
  }
  const scoped = singleRequestClient(client);
  const {createHash} = await import('node:crypto');
  const hash = createHash('sha256');
  signal?.throwIfAborted();
  const response = await scoped.files.content(fileId, {
    signal, headers:{'Accept-Encoding':'identity'}, maxRetries:0, fetchOptions:{redirect:'error'},
  }).asResponse();
  const reader = response.body?.getReader();
  if (!reader) throw new TypeError('Missing File response body');
  const abort = () => { void reader.cancel(signal.reason).catch(() => {}); };
  let finished = false;
  try {
    signal?.addEventListener('abort', abort, {once:true});
    signal?.throwIfAborted();
    const h = response.headers, media = h.get('content-type') ?? '';
    const length = h.get('content-length'), transfer = h.get('transfer-encoding');
    if (response.status !== 200 || response.redirected || h.has('content-range') || media.includes(',') ||
        media.split(';')[0].trim().toLowerCase() !== 'application/octet-stream' ||
        (h.get('content-encoding') ?? 'identity').trim().toLowerCase() !== 'identity' ||
        (transfer !== null && (length !== null || transfer.trim().toLowerCase() !== 'chunked')) ||
        (length !== null && (!/^[0-9]+$/.test(length) ||
          (length.replace(/^0+/, '') || '0') !== String(expectedBytes)))) {
      throw new TypeError('Unexpected File representation or length');
    }
    const data = collect ? new Uint8Array(expectedBytes) : null;
    let received = 0;
    for (;;) {
      const {done, value} = await reader.read();
      signal?.throwIfAborted();
      if (done) break;
      if (!(value instanceof Uint8Array) || received + value.byteLength > expectedBytes) {
        throw new TypeError('Unexpected File content or length');
      }
      if (collect) data.set(value, received);
      hash.update(value);
      received += value.byteLength;
    }
    finished = true;
    const observed = hash.digest('hex');
    if (received !== expectedBytes || (sha256 !== firstBatchDownload && observed !== sha256)) {
      throw new TypeError('File length or SHA-256 mismatch');
    }
    if (sha256 === firstBatchDownload) return {chunks:data, sha256:observed};
    return data ?? {file_id:fileId, bytes:received, sha256};
  } finally {
    signal?.removeEventListener('abort', abort);
    if (!finished) await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

// Internal transport for the Batch reader after task and File metadata validation.
export function receiveBatchOutput(client, file, maxBytes, signal) {
  if (file?.purpose !== 'batch_output' || file.status !== 'processed' || file.object !== 'file') {
    throw new TypeError('Expected a Batch output File');
  }
  return downloadFile(client, file.id, {
    expectedBytes:file.bytes, sha256:firstBatchDownload, maxBytes, signal,
  }, true);
}

/** Check the entire stream, retaining only the receipt. */
export function verifyFileContent(client, fileId, options) {
  return downloadFile(client, fileId, options, false);
}

/** Release the payload only after EOF, length and SHA-256 verification. */
export function readVerifiedFile(client, fileId, options) {
  return downloadFile(client, fileId, options, true);
}

/** A pending receipt allows parts, but does not prove a new session. */
export async function createUploadOnce(client, request, {key, capabilities, signal} = {}) {
  const service = uploadCapability(capabilities);
  const body = uploadSource(request);
  if (typeof key !== 'string' || !/^[!-+\--~]{1,255}$/.test(key) ||
      !count(service.max_bytes, 2**33) || body.bytes > service.max_bytes ||
      service.expires_seconds !== 3600) {
    throw new TypeError('Invalid Upload key or advertised limits');
  }
  const wire = await singleWriteClient(client).uploads.create(body, {
    headers: {'Idempotency-Key': key}, signal,
  }).asResponse();
  const value = uploadReceipt(await parseObject(wire, uploadIntegerFields), body, null);
  if (value.status !== 'pending') {
    throw new TypeError('Upload is no longer pending. Check the original creation key');
  }
  return value;
}

function multipartClient(client, path, key, lookup, signal) {
  if (typeof key !== 'string' || !/^[!-+\--~]{1,255}$/.test(key)) {
    throw new TypeError('Invalid multipart operation key');
  }
  const scoped = singleWriteClient(client);
  const build = scoped.buildRequest.bind(scoped);
  // Losing the marker would turn a receipt lookup into a fresh creation.
  const target = scoped.buildURL(path, {}) + (lookup ? '?q4t_replay_only=true' : '');
  scoped.buildRequest = async (...args) => {
    const result = await build(...args);
    const {url, req} = result;
    if (String(url) !== target || req.method.toUpperCase() !== 'POST' ||
        req.headers.get('idempotency-key') !== key || req.headers.has('content-type') ||
        !(req.body instanceof FormData)) {
      throw new TypeError('Unexpected multipart request');
    }
    return result;
  };
  return {scoped, options:{signal,headers:{'Idempotency-Key':key},
    query:lookup ? {q4t_replay_only:'true'} : {}}};
}

function checkBinary(data, limit, maximum) {
  if (!(data instanceof Uint8Array) || !(data.buffer instanceof ArrayBuffer) ||
      !count(limit, maximum) || data.byteLength > limit) {
    throw new TypeError('Expected original bytes within the advertised limit');
  }
}

async function fileTransfer(client, request, {key, capabilities, signal, fileId = null}, lookup) {
  const service = capabilities?.files;
  const info = service?.creation_receipt;
  if (service?.profile !== 'q4t-files-v1' || service.endpoint !== '/v1/files' ||
      service.create !== true || service.multipart !== true || info?.header !== 'Idempotency-Key' ||
      info.retention_seconds !== 86400 || info.lookup_query !== 'q4t_replay_only=true' ||
      info.match !== 'same_client_key_metadata_and_file_bytes' ||
      info.missing_receipt !== 'stored_write_outcome_unknown') {
    throw new TypeError('File creation receipt is unavailable');
  }
  if (!record(request) || Object.hasOwn(request,'bytes') ||
      (fileId !== null && (!lookup || typeof fileId !== 'string' || !/^file_[0-9a-f]{32}$/.test(fileId)))) {
    throw new TypeError('Invalid File request');
  }
  const {data,...metadata} = request;
  checkBinary(data, service.max_file_bytes, 512 * 2**20);
  const original = uploadSource({...metadata, bytes:data.byteLength});
  const {filename, mime_type, purpose, expires_after} = original;
  // The Node SDK strips directories. Stop before even a keyed submission
  // could store the wrong filename. File also lowercases MIME types and the
  // native multipart reader treats backslashes as quoted-pair escapes.
  if (filename.includes('/') || /[\x00-\x1f"\\\x7f]/.test(filename) || !/^[!-~][ -~]*$/.test(mime_type) ||
      mime_type.endsWith(' ') || mime_type !== mime_type.toLowerCase()) {
    throw new TypeError('Expected round-trippable File metadata');
  }
  const {scoped, options} = multipartClient(client, '/files', key, lookup, signal);
  const file = new File([data], filename, {type:mime_type});
  const body = expires_after ? {file,purpose,expires_after} : {file,purpose};
  const wire = await scoped.files.create(body, options).asResponse();
  return processedFile(await parseObject(wire, uploadIntegerFields), original, fileId);
}

export async function createFileOnce(client, request, options) {
  return fileTransfer(client, request, options, false);
}

export async function recoverFileWrite(client, request, options) {
  return fileTransfer(client, request, options, true);
}

async function partTransfer(client, data, {key, capabilities, uploadId, partId = null, signal}, lookup) {
  const service = uploadCapability(capabilities);
  checkBinary(data, service.max_part_bytes, 64 * 2**20);
  if (service.parts !== true || typeof uploadId !== 'string' || !/^upload_[0-9a-f]{32}$/.test(uploadId) ||
      (partId !== null && (!lookup || typeof partId !== 'string' || !/^part_[0-9a-f]{32}$/.test(partId)))) {
    throw new TypeError('Invalid Upload Part or unavailable receipt');
  }
  const {scoped, options} = multipartClient(client, '/uploads/'+uploadId+'/parts', key, lookup, signal);
  const body = {data:new File([data],'blob')};
  const wire = await scoped.uploads.parts.create(uploadId,body,options).asResponse();
  const row = await parseObject(wire, uploadIntegerFields);
  if (Object.keys(row).length !== 4 || row.object !== 'upload.part' || row.upload_id !== uploadId ||
      !count(row.created_at) || row.created_at === 0 || typeof row.id !== 'string' ||
      !/^part_[0-9a-f]{32}$/.test(row.id) || (partId !== null && row.id !== partId)) {
    throw new TypeError('Unexpected Upload Part receipt');
  }
  return row;
}

export async function addUploadPartOnce(client, data, options) {
  return partTransfer(client, data, options, false);
}

export async function recoverUploadPart(client, data, options) {
  return partTransfer(client, data, options, true);
}

function uploadAction(request, uploadId) {
  if (typeof uploadId !== 'string' || !/^upload_[0-9a-f]{32}$/.test(uploadId)) {
    throw new TypeError('Expected the original Upload ID');
  }
  return uploadSource(request);
}

/** Send exactly one ordered completion, retaining repeated parts and MD5 spelling. */
export async function completeUploadOnce(client, request, {uploadId, completion, signal} = {}) {
  const original = uploadAction(request, uploadId);
  if (!record(completion)) throw new TypeError('Expected the original Upload completion body');
  const body = {...completion};
  if (Object.keys(body).some(k => !['part_ids', 'md5'].includes(k)) ||
      (Object.hasOwn(body, 'md5') && (typeof body.md5 !== 'string' || !/^[0-9a-fA-F]{32}$/.test(body.md5)))) {
    throw new TypeError('Invalid Upload completion body');
  }
  const parts = body.part_ids;
  if (!Array.isArray(parts) || parts.length > 8192 || (!parts.length && original.bytes)) {
    throw new TypeError('Expected an ordered Upload part list');
  }
  body.part_ids = Array.from({length:parts.length}, (_,i) => parts[i]);
  if (body.part_ids.some(v => typeof v !== 'string' || !/^part_[0-9a-f]{32}$/.test(v))) {
    throw new TypeError('Invalid Upload part ID');
  }
  const wire = await singleWriteClient(client).post('/uploads/'+uploadId+'/complete', {body, signal}).asResponse();
  const value = uploadReceipt(await parseObject(wire, uploadIntegerFields), original, uploadId);
  if (value.status !== 'completed') {
    throw new TypeError('Expected a completed Upload and its file');
  }
  return value;
}

/** Initial cancellation only. An expired Upload stays expired. */
export async function cancelUploadOnce(client, request, {uploadId, signal} = {}) {
  const original = uploadAction(request, uploadId);
  const wire = await singleWriteClient(client).post('/uploads/'+uploadId+'/cancel', {signal}).asResponse();
  const value = uploadReceipt(await parseObject(wire, uploadIntegerFields), original, uploadId);
  if (!['cancelled','expired'].includes(value.status)) throw new TypeError('Unexpected Upload cancellation state');
  return value;
}

/** Pass null only when the original create reply and upload ID were lost. */
export async function recoverUploadWrite(client, request, {key, uploadId, capabilities, signal} = {}) {
  const body = uploadLookup(request, key, uploadId, capabilities);
  return lookupUpload(client, body, key, uploadId, signal);
}

async function lookupUpload(client, body, key, uploadId, signal) {
  const wire = await singleWriteClient(client).post('/uploads', {
    headers: {'Idempotency-Key': key}, body, signal,
  }).asResponse();
  return uploadReceipt(await parseObject(wire, uploadIntegerFields), body, uploadId);
}

/** Verify a completed session and its streamed content. Pass null only for a lost File ID. */
export async function verifyCompletedUpload(client, request, {
  key, uploadId, fileId, sha256, capabilities, signal,
}) {
  if (uploadId === null || typeof sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(sha256) ||
      (fileId !== null && (typeof fileId !== 'string' || !/^file_[0-9a-f]{32}$/.test(fileId)))) {
    throw new TypeError('Expected Upload ID, known File ID or null, and original SHA-256');
  }
  signal?.throwIfAborted();
  const body = uploadLookup(request, key, uploadId, capabilities);
  client = fileOperationClient(client);
  const upload = await lookupUpload(client, body, key, uploadId, signal);
  if (upload.status !== 'completed' || (fileId !== null && fileId !== upload.file.id)) {
    throw new TypeError('Upload completion or File identity unconfirmed');
  }
  signal?.throwIfAborted();
  const content = await verifyFileContent(client, upload.file.id, {expectedBytes:upload.bytes, sha256, signal});
  return {upload, content};
}

// Verify the original spelling before accepting a rounded day, timestamp,
// line number, request or token count as an integer.
const integerFields = new Set([
  'days', 'created_at', 'last_active_at', 'expires_at', 'in_progress_at', 'finalizing_at',
  'cancelling_at', 'completed_at', 'cancelled_at', 'failed_at', 'expired_at', 'line',
  'total', 'completed', 'failed', 'input_tokens', 'output_tokens', 'total_tokens',
  'cached_tokens', 'reasoning_tokens',
]);

export function exactInteger(token) {
  if (typeof token !== 'string') return false;
  const [mantissa, exponent = '0'] = token.toLowerCase().replace(/^-/, '').split('e');
  const digits = mantissa.replace('.', '');
  const shift = Number(exponent) - (mantissa.split('.')[1] ?? '').length;
  return shift >= 0 || /^0+$/.test(digits) ||
    (digits.length + shift > 0 && /^0+$/.test(digits.slice(digits.length + shift)));
}

/** Count initial input once, before SDK decoding can discard duplicate or rounded fields. */
export async function countResponseInputTokens(client, request, options = {}) {
  if (!record(request) || !record(options) ||
      Object.keys(options).some(key => !['beta', 'multiAgent', 'signal'].includes(key))) {
    throw new TypeError('Expected an input token request and selector options');
  }
  const {beta = false, multiAgent = false, signal} = options;
  if (typeof beta !== 'boolean' || typeof multiAgent !== 'boolean') {
    throw new TypeError('Expected boolean beta and multiAgent selectors');
  }
  const path = '/responses/input_tokens' + (beta ? '?beta=true' : '');
  const send = {body:request, signal};
  if (multiAgent) send.headers = {'OpenAI-Beta':'responses_multi_agent=v1'};
  const wire = await singleWriteClient(client).post(path, send).asResponse();
  const value = await parseObject(wire);
  if (Object.keys(value).length !== 2 || !Object.hasOwn(value, 'object') || value.object !== 'response.input_tokens' ||
      !Object.hasOwn(value, 'input_tokens') || !count(value.input_tokens)) {
    throw new TypeError('Unexpected Responses input token count');
  }
  return value.input_tokens;
}

function resultModel(request, expectedModel) {
  if (!record(request) || !Object.hasOwn(request, 'input') ||
      (Object.hasOwn(request, 'model') && (typeof request.model !== 'string' || !request.model)) ||
      (expectedModel !== undefined && (typeof expectedModel !== 'string' || !expectedModel))) {
    throw new TypeError('Expected a JSON request with input and valid model IDs');
  }
  return expectedModel ?? request.model;
}

function embeddingPlan(body, expectedModel) {
  const model = resultModel(body, expectedModel);
  const native = model === 'qwen3-embedding-0.6b';
  const width = native ? 1024 : 2560;
  const {dimensions = width, encoding_format:encoding = 'base64', input} = body;
  if (!body.model || !['base64', 'float'].includes(encoding) ||
      !count(dimensions, width) || dimensions < (native ? 32 : 1)) {
    throw new TypeError('Invalid embedding model, encoding or dimensions');
  }
  const inputs = typeof input === 'string' || (Array.isArray(input) && typeof input[0] === 'number')
    ? [input] : input;
  if (!Array.isArray(inputs) || !inputs.length || inputs.length > 2048) {
    throw new TypeError('Expected embedding inputs');
  }
  let tokens;
  if (!Array.from(inputs).every(x => typeof x === 'string' && x)) {
    tokens = 0;
    for (const seq of inputs) {
      if (!Array.isArray(seq) || !seq.length || seq.length > 8192 ||
          !Array.from(seq).every(id => count(id)) || (tokens += seq.length) > 300000) {
        throw new TypeError('Expected text or token ID sequences');
      }
    }
  }
  return {model, size:inputs.length, dimensions, encoding, tokens};
}

function embeddingVector(encoded, size, encoding) {
  let vector = encoded;
  if (encoding === 'base64') {
    if (typeof encoded !== 'string' || encoded.length !== Math.ceil(size * 4 / 3) * 4) {
      throw new TypeError('Invalid embedding size');
    }
    const bytes = Buffer.from(encoded, 'base64');
    if (bytes.length !== size * 4 || bytes.toString('base64') !== encoded) {
      throw new TypeError('Invalid embedding encoding');
    }
    vector = Array.from({length:size}, (_, i) => bytes.readFloatLE(i * 4));
  }
  if (!Array.isArray(vector) || vector.length !== size ||
      !vector.every(x => Number.isFinite(x) && Math.abs(x) <= 1)) {
    throw new TypeError('Invalid embedding components');
  }
  const norm = vector.reduce((sum, x) => sum + x*x, 0);
  if (Math.abs(norm - 1) >= 2e-6) throw new TypeError('Invalid embedding norm');
  return vector;
}

const embeddingIntegers = new Set(['index', 'total_tokens', 'prompt_tokens']);

/** Check a full q4t embedding result. Decode implicit base64 as the SDK does. */
export async function createEmbeddings(client, request, {expectedModel, signal} = {}) {
  const body = structuredClone(request);
  const {model, size, dimensions, encoding, tokens} = embeddingPlan(body, expectedModel);
  const decode = body.encoding_format === undefined;
  body.encoding_format = encoding;
  const wire = await singleWriteClient(client).post('/embeddings', {body, signal}).asResponse();
  const value = await parseObject(wire, embeddingIntegers, exactEmbeddingNumber);
  const {data, usage} = value;
  if (!hasFields(value, ['object','model','usage','data']) || value.object !== 'list' ||
      value.model !== model || !Array.isArray(data) || data.length !== size ||
      !hasFields(usage, ['prompt_tokens','total_tokens']) ||
      !count(usage.prompt_tokens, Math.min(300000, size * 8192)) || usage.prompt_tokens < size ||
      usage.prompt_tokens !== usage.total_tokens || (tokens !== undefined && tokens !== usage.prompt_tokens)) {
    throw new TypeError('Incomplete embedding result or inconsistent usage');
  }
  for (const [index, row] of data.entries()) {
    if (!hasFields(row, ['object','index','embedding']) || row.object !== 'embedding' || row.index !== index) {
      throw new TypeError('Unexpected embedding index');
    }
    const vector = embeddingVector(row.embedding, dimensions, encoding);
    if (decode) row.embedding = vector;
  }
  return value;
}

const moderationCategories = [
  'harassment', 'harassment/threatening', 'hate', 'hate/threatening',
  'illicit', 'illicit/violent', 'self-harm', 'self-harm/instructions',
  'self-harm/intent', 'sexual', 'sexual/minors', 'violence', 'violence/graphic',
];
const imageCategories = new Set([...moderationCategories.slice(6,10), ...moderationCategories.slice(11)]);

function hasFields(value, keys) {
  return record(value) && Object.keys(value).length === keys.length && keys.every(k => Object.hasOwn(value, k));
}

function moderationPlan(input) {
  if (typeof input === 'string') return {size:1, text:true, image:false};
  if (!Array.isArray(input) || !input.length || input.length > 256) {
    throw new TypeError('Expected moderation inputs');
  }
  if (input.length <= 32 && Array.from(input).every(x => typeof x === 'string')) {
    return {size:input.length, text:true, image:false};
  }
  const kinds = new Set();
  for (const part of input) {
    if (!record(part) || !['text', 'image_url'].includes(part.type)) {
      throw new TypeError('Expected one moderation content group');
    }
    if (part.type === 'text') {
      if (!hasFields(part, ['type','text']) || typeof part.text !== 'string') {
        throw new TypeError('Invalid moderation text part');
      }
    } else if (!hasFields(part, ['type','image_url']) || !hasFields(part.image_url, ['url']) ||
        typeof part.image_url.url !== 'string' || !part.image_url.url) {
      throw new TypeError('Invalid moderation image part');
    }
    kinds.add(part.type);
  }
  return {size:1, text:kinds.has('text'), image:kinds.has('image_url')};
}

function checkModeration(row, plan) {
  const fields = ['categories','category_scores','category_applied_input_types'];
  if (!hasFields(row, ['flagged', ...fields]) || !fields.every(k => hasFields(row[k], moderationCategories))) {
    throw new TypeError('Missing moderation category');
  }
  let flagged = false;
  for (const name of moderationCategories) {
    const types = plan.text ? ['text'] : [];
    if (plan.image && imageCategories.has(name)) types.push('image');
    const actual = row.category_applied_input_types[name];
    const score = row.category_scores[name];
    if (!Array.isArray(actual) || actual.length !== types.length || actual.some((t,i) => t !== types[i]) ||
        !Number.isFinite(score) || score < 0 || score > 1 || (!types.length && score !== 0) ||
        row.categories[name] !== (score >= 0.5)) {
      throw new TypeError('Inconsistent moderation category');
    }
    flagged ||= row.categories[name];
  }
  if (row.flagged !== flagged) throw new TypeError('Inconsistent moderation flag');
}

function exactEmbeddingNumber(value, source) {
  return (value !== 0 && Math.abs(value) !== 1) || exactInteger(source);
}

// Do not let a rounded decimal cross an endpoint or the decision threshold.
function exactScore(value, source) {
  if (value === 0 || value === 1) return exactInteger(source);
  if (value !== 0.5) return true;
  return typeof source === 'string' && /^0*50*$/.test(source.split(/[eE]/)[0].replace('.', ''));
}

/** Check all q4t results before exposing a moderation decision. */
export async function createModeration(client, request, {expectedModel, signal} = {}) {
  const body = structuredClone(request);
  const model = resultModel(body, expectedModel);
  const plan = moderationPlan(body.input);
  const wire = await singleWriteClient(client).post('/moderations', {body, signal}).asResponse();
  const value = await parseObject(wire, integerFields, exactScore);
  if (!hasFields(value, ['id','model','results']) || !text(value.id, 128) || !value.id ||
      !text(value.model, Number.MAX_SAFE_INTEGER) || !value.model || (model && value.model !== model) ||
      !Array.isArray(value.results) || value.results.length !== plan.size) {
    throw new TypeError('Incomplete moderation result');
  }
  for (const row of value.results) checkModeration(row, plan);
  return value;
}

function decisionPlan(body) {
  const model = resultModel(body);
  if (!model || !Array.isArray(body.questions) || !body.questions.length || body.questions.length > 400) {
    throw new TypeError('Expected a model and Decision questions');
  }
  return Array.from(body.questions, q => {
    if (!record(q) || !['predicate','choice','score'].includes(q.type) ||
        (q.name !== undefined && typeof q.name !== 'string')) {
      throw new TypeError('Invalid Decision question');
    }
    const plan = {type:q.type, name:q.name ?? null};
    if (q.type === 'predicate') return plan;
    const choices = q.type === 'choice';
    const items = choices ? q.choices : q.levels;
    if (!Array.isArray(items) || items.length < 2 || items.length > (choices ? 255 : 10)) {
      throw new TypeError('Invalid Decision alternatives');
    }
    const options = Array.from(items, item => {
      const value = choices ? item?.value : item?.label;
      if (!record(item) || (typeof value !== 'string' && !(choices && typeof value === 'boolean'))) {
        throw new TypeError('Invalid Decision alternative');
      }
      return value;
    });
    if (choices && new Set(options).size !== options.length) throw new TypeError('Duplicate Decision choice');
    return {...plan, options};
  });
}

const probability = x => Number.isFinite(x) && x >= 0 && x <= 1;

function checkDecisionAnswer(answer, {type, name, options}) {
  if (!record(answer) || answer.name !== name) throw new TypeError('Unexpected Decision answer name');
  if (answer.type === 'refusal' && hasFields(answer, ['name','type'])) return;
  if (answer.type !== type) throw new TypeError('Unexpected Decision answer type');
  if (type === 'predicate') {
    if (!hasFields(answer, ['type','name','probability']) || !probability(answer.probability)) {
      throw new TypeError('Invalid Decision predicate');
    }
    return;
  }
  const rows = answer.probabilities;
  if (!hasFields(answer, ['type','name','probabilities','confidence',type]) ||
      !probability(answer.confidence) || !Array.isArray(rows) || rows.length !== options.length) {
    throw new TypeError('Incomplete Decision distribution');
  }
  let mass = 0, best = 0, score = 0;
  for (const [index, row] of rows.entries()) {
    if (type === 'choice') {
      if (!hasFields(row, ['value','probability']) || row.value !== options[index]) {
        throw new TypeError('Decision choice order or type changed');
      }
    } else if (!hasFields(row, ['value','probability','label']) ||
               row.value !== index || row.label !== options[index]) {
      throw new TypeError('Decision level order or label changed');
    }
    if (!probability(row.probability)) throw new TypeError('Invalid Decision probability');
    mass += row.probability;
    score += index * row.probability;
    best = Math.max(best, row.probability);
  }
  // The unconditioned confidence can be lower than the winning probability.
  if (Math.abs(mass - 1) > 1e-9 || answer.confidence > best + 1e-8) {
    throw new TypeError('Inconsistent Decision probabilities or confidence');
  }
  if (type === 'choice') {
    // Use the first maximum in wire order, as in the project record check.
    if (rows.find(row => row.probability === best).value !== answer.choice) {
      throw new TypeError('Decision choice differs from the best candidate');
    }
  } else if (!Number.isFinite(answer.score) || answer.score < 0 || answer.score > options.length - 1 ||
             Math.abs(score - answer.score) > 1e-8) {
    throw new TypeError('Inconsistent Decision score');
  }
}

const decisionIntegers = new Set(['input_tokens', 'cached_tokens', 'cache_write_tokens',
  'output_tokens', 'reasoning_tokens', 'total_tokens', 'value']);

function checkDecisionUsage(usage, size) {
  const fields = ['input_tokens','input_tokens_details','output_tokens','output_tokens_details','total_tokens'];
  if (!hasFields(usage, fields) || !hasFields(usage.input_tokens_details, ['cached_tokens','cache_write_tokens']) ||
      !hasFields(usage.output_tokens_details, ['reasoning_tokens'])) {
    throw new TypeError('Incomplete Decision usage');
  }
  const {input_tokens:input, output_tokens:output, total_tokens:total} = usage;
  const {cached_tokens:read, cache_write_tokens:write} = usage.input_tokens_details;
  if (![input,output,total,read,write].every(n => count(n, 2147483647)) ||
      input < size || output !== size || total !== input + output || read + write > input ||
      usage.output_tokens_details.reasoning_tokens !== 0) {
    throw new TypeError('Inconsistent Decision usage');
  }
}

/** Submit a direct Decisions request once. Preserve individual refusals in question order. */
export async function createDecision(client, request, {signal} = {}) {
  const body = structuredClone(request);
  const questions = decisionPlan(body);
  const wire = await singleWriteClient(client).post('/decisions', {body, signal}).asResponse();
  const data = await parseObject(wire, decisionIntegers,
    (value, source) => !Number.isInteger(value) || exactInteger(source));
  if (!hasFields(data, ['model','answers','usage']) || data.model !== body.model ||
      !Array.isArray(data.answers) || data.answers.length !== questions.length) {
    throw new TypeError('Incomplete Decision result');
  }
  checkDecisionUsage(data.usage, questions.length);
  data.answers.forEach((answer, i) => checkDecisionAnswer(answer, questions[i]));
  return data;
}

async function readObject(client, path, headers, signal) {
  return getObject(singleRequestClient(client), path, headers, signal);
}

async function getObject(scoped, path, headers, signal, fields) {
  const wire = await scoped.get(path, {
    headers, signal, maxRetries: 0, fetchOptions: {redirect: 'error'},
  }).asResponse();
  return parseObject(wire, fields);
}

async function parseObject(wire, exactFields = integerFields, checkNumber) {
  return parseResponseObject(await responseText(wire), exactFields, checkNumber);
}

// Shared by the SDK bridge (captured bytes) and direct application clients.
export async function responseText(wire, expectedMedia = 'application/json', captured) {
  const bytes = await responseBytes(wire, expectedMedia, captured);
  return new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(bytes);
}

export async function responseBytes(wire, expectedMedia, captured, allowEmpty = false) {
  return checkedResponseBytes(wire, expectedMedia, captured, allowEmpty, TypeError);
}

async function checkedResponseBytes(wire, expectedMedia, captured, allowEmpty, Invalid) {
  const h = wire.headers, media = h.get('content-type') ?? '';
  const length = h.get('content-length'), transfer = h.get('transfer-encoding');
  const coding = (h.get('content-encoding') ?? 'identity').toLowerCase().split(',').map(s => s.trim());
  if (wire.status !== 200 || h.has('content-range') || media.includes(',') ||
      media.split(';')[0].trim().toLowerCase() !== expectedMedia ||
      (transfer !== null && (length !== null || transfer.trim().toLowerCase() !== 'chunked')) ||
      coding.some(v => !['gzip','x-gzip','br','deflate','zstd','identity'].includes(v)) ||
      (length !== null && (!/^[0-9]+$/.test(length) || (!allowEmpty && !/[1-9]/.test(length))))) {
    if (!captured) await wire.body?.cancel().catch(() => {});
    throw new Invalid('Unexpected status response');
  }
  const bytes = captured ?? await wire.arrayBuffer();
  if (length !== null && coding.every(v => v === 'identity') &&
      (length.replace(/^0+/, '') || '0') !== String(bytes.byteLength)) throw new Invalid('Unexpected status response length');
  return bytes;
}

export function parseResponseObject(text, exactFields = integerFields, checkNumber) {
  return decodeResponseObject(text, exactFields, checkNumber);
}

function exactHistoryNumber(value, token) {
  if (!Number.isFinite(value) || typeof token !== 'string') return false;
  if (token === String(value)) return true;
  // Accept alternate decimal and exponent spellings, without constructing
  // an integer whose size depends on the exponent.
  function parts(source) {
    const [mantissa, exponent = '0'] = source.toLowerCase().split('e');
    const fraction = (mantissa.split('.')[1] ?? '').length;
    const digits = mantissa.replace(/^-/, '').replace('.', '').replace(/^0+/, '');
    let end = digits.length;
    while (end && digits[end - 1] === '0') end--;
    if (!end) return '0';
    return digits.slice(0, end) + 'e' + (Number(exponent) - fraction + digits.length - end);
  }
  // The sign of a nonzero parsed number is necessarily the token's sign.
  return parts(token) === parts(String(value));
}

function decodeResponseObject(text, exactFields, checkNumber, rounded, lossy) {
  // As in files_client, compare the number of names after decoding to the
  // number of unquoted colons. This catches escaped and nested duplicates.
  let fields = 0, quoted = false, data;
  try {
    data = JSON.parse(text, function(key, value, context) {
      if (value !== null && typeof value === 'object' && !Array.isArray(value))
        fields += Object.keys(value).length;
      if (Number.isSafeInteger(value) && exactFields.has(key) &&
          !exactInteger(context?.source)) return NaN;
      if (checkNumber && typeof value === 'number' && !checkNumber(value, context?.source)) return NaN;
      // Revivers visit children first. Mark only their enclosing objects
      // so a rounded score outside an MCP receipt cannot invalidate the page.
      if (lossy && (lossy.has(value) || (typeof value === 'number' && !exactHistoryNumber(value, context?.source)))) {
        if (!lossy.has(this)) lossy.set(this, new Map());
        lossy.get(this).set(key, context?.source);
      }
      // Only typed content below will inspect these containers. Opaque tool
      // arguments may have properties with the same names.
      if (rounded && Number.isSafeInteger(value) && !exactInteger(context?.source)) {
        if (!rounded.has(this)) rounded.set(this, new Set());
        rounded.get(this).add(key);
      }
      return value;
    });
  } catch (error) {
    if (!(error instanceof SyntaxError || error instanceof RangeError)) throw error;
    throw new TypeError('Unexpected status response JSON');
  }
  for (let i = 0; i < text.length; ++i) {
    if (quoted && text[i] === '\\') ++i;
    else if (text[i] === '"') quoted = !quoted;
    else if (!quoted && text[i] === ':') --fields;
  }
  if (fields || !data || typeof data !== 'object' || Array.isArray(data))
    throw new TypeError('Unexpected status response object');
  return data;
}

function chatKitIdentity(sessionId, expiresAt) {
  if (typeof sessionId !== 'string' || !/^cksess_[A-Za-z0-9_-]{1,121}$/.test(sessionId) ||
      !Number.isSafeInteger(expiresAt) || expiresAt < 1) {
    throw new TypeError('Expected the original ChatKit session ID and expiry');
  }
}

/** Send one cancellation, projecting only identity, expiry and final status. */
export async function cancelChatKitSessionOnce(client, sessionId, {expiresAt, signal} = {}) {
  chatKitIdentity(sessionId, expiresAt);
  const wire = await singleWriteClient(client).post('/chatkit/sessions/'+sessionId+'/cancel',
    {headers:{'OpenAI-Beta':'chatkit_beta=v1'}, signal}).asResponse();
  const data = await parseObject(wire);
  if (data.object !== 'chatkit.session' || data.id !== sessionId || data.expires_at !== expiresAt ||
      !['cancelled','expired'].includes(data.status)) throw new TypeError('Unexpected ChatKit cancellation receipt');
  // A full session carries a client secret. Never return the raw object.
  return {id:data.id, object:data.object, expires_at:data.expires_at, status:data.status};
}

/** Read current grant state once. It cannot identify a particular cancellation. */
export async function readChatKitSessionStatus(client, sessionId, {expiresAt, capabilities, signal} = {}) {
  const service = capabilities?.chatkit, info = service?.session_status;
  if (service?.selector !== 'chatkit_beta=v1' || info?.method !== 'GET' || info.client_secret !== false ||
      info.path !== '/v1/chatkit/sessions/{session_id}/status' || info.retention_after_expiry_seconds !== 86400) {
    throw new TypeError('ChatKit session status is unavailable');
  }
  chatKitIdentity(sessionId, expiresAt);
  const data = await readObject(client, '/chatkit/sessions/' + sessionId + '/status',
    {'OpenAI-Beta':'chatkit_beta=v1'}, signal);
  if (Object.keys(data).length !== 4 || data.object !== 'q4t.chatkit.session_status' ||
      data.id !== sessionId || data.expires_at !== expiresAt ||
      !['active','cancelled','expired'].includes(data.status)) {
    throw new TypeError('Unexpected ChatKit session status');
  }
  return data;
}

// Both vector batch discriminators are native, depending on the SDK profile.
const cancellationTargets = [
  [/^\/v1\/batches\/(batch_[A-Za-z0-9_-]{1,122})\/cancel$/,
    ['batch'], null, 'cancelled', ['validating','in_progress','finalizing','cancelling'],
    ['completed','failed','expired']],
  [/^\/v1\/evals\/(eval_[A-Za-z0-9_-]{1,123})\/runs\/(evalrun_[A-Za-z0-9_-]{1,120})\/cancel$/,
    ['eval.run'], 'eval_id', 'canceled', ['queued','in_progress'], ['completed','failed']],
  [/^\/v1\/threads\/(thread_[A-Za-z0-9_-]{1,121})\/runs\/(run_[A-Za-z0-9_-]{1,124})\/cancel$/,
    ['thread.run'], 'thread_id', 'cancelled', ['queued','in_progress','requires_action','cancelling'],
    ['completed','failed','expired','incomplete']],
  [/^\/v1\/vector_stores\/(vs_[A-Za-z0-9_-]{1,125})\/file_batches\/(vsfb_[A-Za-z0-9_-]{1,123})\/cancel$/,
    ['vector_store.files_batch','vector_store.file_batch'], 'vector_store_id', 'cancelled',
    ['in_progress'], ['completed','failed']],
];

/** Send one initial DELETE, preserving the original path and beta selector. */
export async function deleteResponseOnce(client, target, options = {}) {
  if (!options || typeof options !== 'object' || Array.isArray(options) ||
      Object.keys(options).some(key => !['multiAgent','signal'].includes(key))) {
    throw new TypeError('Keep the beta selector on the original response deletion target');
  }
  const {multiAgent = false, signal} = options;
  const match = typeof target === 'string' &&
    /^\/v1\/responses\/(resp_[A-Za-z0-9_-]{1,123})(?:\?beta=true)?$/.exec(target);
  if (!match || typeof multiAgent !== 'boolean') {
    throw new TypeError('Expected the original /v1 response deletion target and a boolean multiAgent');
  }
  const headers = multiAgent ? {'OpenAI-Beta':'responses_multi_agent=v1'} : {};
  const scoped = singleWriteClient(client);
  checkResponseHeaders(scoped);
  // The SDK's parsed result can discard the receipt. Always check the wire.
  const wire = await scoped.delete(target.slice(3), {headers, signal}).asResponse();
  const data = await parseObject(wire);
  if (Object.keys(data).length !== 3 || data.deleted !== true ||
      data.id !== match[1] || data.object !== 'response.deleted') {
    throw new TypeError('Unexpected response deletion receipt');
  }
  return data;
}

function cancellationTarget(target) {
  for (const [pattern, kinds, parent, cancelled, pending, other] of cancellationTargets) {
    const match = typeof target === 'string' && pattern.exec(target);
    if (!match) continue;
    const headers = ['thread_id','vector_store_id'].includes(parent) ? {'OpenAI-Beta': 'assistants=v2'} : {};
    return { match, kinds, parent, cancelled, pending, other, headers };
  }
  throw new TypeError('Expected the original /v1 cancellation target');
}

function cancellationStatus(data, { match, kinds, parent, cancelled, pending, other }, direct) {
  if (!kinds.includes(data?.object) || data.id !== match.at(-1) || (parent && data[parent] !== match[1])) {
    throw new TypeError(direct ? 'Unexpected cancellation resource' : 'Unexpected cancellation lookup resource');
  }
  const {id, object, status} = data;
  // Batch preserves a durable finalization failure. Batch and Evals reject
  // cancellation of conflicting terminal states with HTTP 409. Threads
  // drain the current response before returning a successful POST.
  if (direct && ((!parent && !['cancelled','cancelling','finalizing'].includes(status)) ||
      (parent === 'eval_id' && status !== 'canceled') || (parent === 'thread_id' && pending.includes(status)))) {
    throw new TypeError('Unexpected direct cancellation status');
  }
  const state = status === cancelled ? 'cancelled' : pending.includes(status) ? 'pending' :
    other.includes(status) ? 'other_terminal' : null;
  if (!state) throw new TypeError(direct ? 'Unexpected cancellation status' : 'Unexpected cancellation lookup status');
  return {id, object, status, state};
}

/** Send the initial POST once. After a lost reply, use readCancellationStatus. */
export async function cancelJobOnce(client, target, {signal} = {}) {
  const spec = cancellationTarget(target);
  // Older Evals resource methods can omit the /cancel suffix.
  const wire = await singleWriteClient(client).post(target.slice(3), {headers: spec.headers, signal}).asResponse();
  return cancellationStatus(await parseObject(wire), spec, true);
}

/** Read current state once. Errors including a 404 leave the outcome unknown. */
export async function readCancellationStatus(client, target, {signal} = {}) {
  const spec = cancellationTarget(target);
  const data = await readObject(client, target.slice(3, -'/cancel'.length), spec.headers, signal);
  return cancellationStatus(data, spec, false);
}

/** Read current activity once. Never repeat a search or infer who last touched the store. */
export async function readVectorActivity(client, target, {signal} = {}) {
  const match = typeof target === 'string' &&
    /^\/v1\/vector_stores\/(vs_[A-Za-z0-9_-]{1,125})\/search$/.exec(target);
  if (!match) throw new TypeError('Expected the original /v1 vector search target');
  const path = target.slice(3, -'/search'.length);
  const data = await readObject(client, path, {'OpenAI-Beta':'assistants=v2'}, signal);
  const {id, status, created_at, last_active_at, expires_at, expires_after:policy} = data;
  if (data.object !== 'vector_store' || id !== match[1] ||
      !['in_progress','completed','expired'].includes(status) ||
      !count(created_at) || !created_at || !count(last_active_at) || last_active_at < created_at ||
      !Object.hasOwn(data, 'expires_at')) throw new TypeError('Unexpected vector store activity');
  if (policy == null) {
    if (expires_at !== null || status === 'expired') throw new TypeError('Unexpected vector store expiry');
  } else if (!record(policy) || Object.keys(policy).length !== 2 || policy.anchor !== 'last_active_at' ||
             !count(policy.days, 365) || !policy.days || !count(expires_at) ||
             expires_at !== last_active_at + 86400 * policy.days) {
    throw new TypeError('Unexpected vector store expiry policy');
  }
  return {id, status, last_active_at, expires_at};
}

const nativeContainer = id => typeof id === 'string' && /^cntr_[0-9a-f]{32}$/.test(id);

/** A collection read does not extend the workspace lifetime. Never infer deletion. */
export async function readContainerVisibility(client, containerId, {maxPages = 10, signal} = {}) {
  if (!nativeContainer(containerId)) throw new TypeError('Expected an original native container ID');
  if (!count(maxPages, 1000) || !maxPages) throw new TypeError('Expected a budget of 1 to 1000 pages');
  const scoped = singleRequestClient(client, true);
  const seen = new Set();
  let previous;
  for (let i = 0; i < maxPages; ++i) {
    const query = {limit:100, order:'desc'};
    if (previous) query.after = previous.id;
    const wire = await scoped.get('/containers', {
      query, signal, maxRetries:0, fetchOptions:{redirect:'error'},
    }).asResponse();
    const page = await parseObject(wire);
    const {data:rows, has_more:more} = page;
    if (page.object !== 'list' || !Array.isArray(rows) || rows.length > 100 ||
        typeof more !== 'boolean' || (!rows.length && (more || previous)))
      throw new TypeError('Unexpected container list');
    let found;
    for (const row of rows) {
      if (!record(row) || row.object !== 'container') throw new TypeError('Unexpected container object');
      const {id, status, created_at, last_active_at} = row;
      if (!nativeContainer(id) || seen.has(id) || !['running','expired'].includes(status) ||
          !count(created_at) || !created_at || !count(last_active_at) || last_active_at < created_at)
        throw new TypeError('Unexpected container identity or activity');
      if (previous && (created_at > previous.created_at ||
          (created_at === previous.created_at && id >= previous.id)))
        throw new TypeError('Container page out of order');
      previous = row;
      seen.add(id);
      if (id === containerId) found = {id, state:status, created_at, last_active_at};
    }
    if (page.first_id !== (rows[0]?.id ?? '') || page.last_id !== (rows.at(-1)?.id ?? ''))
      throw new TypeError('Unexpected container cursor');
    if (found) return found;
    if (!more) return {id:containerId, state:'not_seen'};
  }
  throw new TypeError('Container lookup exceeded the page budget');
}

const inputId = value => typeof value === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(value);

/** Pass processedIds in reading order to check earlier pages on the same response. */
export async function readResponseInputPage(client, responseId, options = {}) {
  const {after = null, processedIds = after === null ? [] : [after],
    order = 'desc', limit = 20, include = [], beta = false, multiAgent = false,
    exactFileSearch = false, signal, ...extra} = options;
  if (Object.keys(extra).length || !inputId(responseId) || !/^resp_.+/.test(responseId))
    throw new TypeError('Invalid response input page options');
  return historyPage(client, '/responses/'+responseId+'/input_items', processedIds,
    {order, limit, include, beta, multiAgent, exactFileSearch, signal, expectedAfter:after});
}

// BEGIN generated conversation shapes (tools/serve_responses/receipt_shapes.py)
const itemFields = new Map([
  ['additional_tools', [{"required":["role","tools"],"fields":{"role":["=assistant","=critic","=developer","=discriminator","=system","=tool","=unknown","=user"],"tools":["array"]},"members":{"tools":354}}]],
  ['apply_patch_call', [{"required":["call_id","operation","status"],"fields":{"call_id":["string"],"caller":["null","object"],"created_by":["string"],"operation":["object"],"status":["=completed","=in_progress"]},"members":{"caller":157,"operation":372}}]],
  ['apply_patch_call_output', [{"required":["call_id","status"],"fields":{"call_id":["string"],"caller":["null","object"],"created_by":["string"],"output":["null","string"],"status":["=completed","=failed"]},"members":{"caller":157}}]],
  ['code_interpreter_call', [{"required":["code","container_id","outputs","status"],"fields":{"code":["null","string"],"container_id":["string"],"outputs":["array","null"],"status":["=completed","=failed","=in_progress","=incomplete","=interpreting"]},"members":{"outputs":119}}]],
  ['compaction', [{"required":["encrypted_content"],"fields":{"created_by":["string"],"encrypted_content":["string"]}}]],
  ['computer_call', [{"required":["call_id","pending_safety_checks","status"],"fields":{"action":["object"],"actions":["array"],"call_id":["string"],"pending_safety_checks":["array"],"status":["=completed","=in_progress","=incomplete"]},"members":{"action":147,"actions":148,"pending_safety_checks":150}}]],
  ['computer_call_output', [{"required":["call_id","output","status"],"fields":{"acknowledged_safety_checks":["array"],"call_id":["string"],"created_by":["string"],"output":["object"],"status":["=completed","=failed","=in_progress","=incomplete"]},"members":{"acknowledged_safety_checks":150,"output":158}}]],
  ['configuration_update', [{"required":[],"fields":{"reasoning":["object"],"text":["object"]},"members":{"reasoning":382,"text":386}}]],
  ['custom_tool_call', [{"required":["call_id","input","name"],"fields":{"async":["false","true"],"call_id":["string"],"caller":["null","object"],"input":["string"],"name":["string"],"namespace":["string"]},"members":{"caller":157}}]],
  ['custom_tool_call_output', [{"required":["call_id","output"],"fields":{"call_id":["string"],"caller":["null","object"],"output":["array","string"]},"members":{"caller":157}}]],
  ['file_search_call', [{"required":["queries","status"],"fields":{"queries":["array"],"results":["array","null"],"status":["=completed","=failed","=in_progress","=incomplete","=searching"]},"members":{"queries":87,"results":95}}]],
  ['function_call', [{"required":["arguments","call_id","name","status"],"fields":{"arguments":["string"],"async":["false","true"],"call_id":["string"],"caller":["null","object"],"created_by":["string"],"name":["string"],"namespace":["string"],"status":["=completed","=in_progress","=incomplete"]},"members":{"caller":157}}]],
  ['function_call_output', [{"required":["output","status"],"fields":{"call_id":["string"],"caller":["null","object"],"created_by":["string"],"name":["string"],"namespace":["string"],"output":["array","string"],"status":["=completed","=in_progress","=incomplete"]},"members":{"caller":157}}]],
  ['image_generation_call', [{"required":["result","status"],"fields":{"action":["=auto","=edit","=generate","null"],"background":["=auto","=opaque","=transparent","null"],"error":["object"],"output_format":["=jpeg","=png","=webp","null"],"quality":["=auto","=high","=low","=max","=medium","=xhigh","null"],"result":["null","string"],"revised_prompt":["null","string"],"size":["=1024x1024","=1024x1536","=1536x1024","null","string"],"status":["=completed","=failed","=generating","=in_progress"]},"members":{"error":378}}]],
  ['local_shell_call', [{"required":["action","call_id","status"],"fields":{"action":["object"],"call_id":["string"],"status":["=completed","=in_progress","=incomplete"]},"members":{"action":388}}]],
  ['local_shell_call_output', [{"required":["call_id","output"],"fields":{"output":["string"],"status":["=completed","=in_progress","=incomplete","null"],"call_id":["nonempty_string"]}}]],
  ['mcp_approval_request', [{"required":["arguments","name","server_label"],"fields":{"arguments":["string"],"name":["string"],"server_label":["string"]}}]],
  ['mcp_approval_response', [{"required":["approval_request_id","approve","request_id"],"fields":{"approval_request_id":["string"],"approve":["boolean"],"reason":["null","string"],"request_id":["string"]}}]],
  ['mcp_call', [{"required":["arguments","name","server_label"],"fields":{"approval_request_id":["null","string"],"arguments":["string"],"error":["null","object"],"name":["string"],"output":["null","string"],"server_label":["string"],"status":["=calling","=completed","=failed","=in_progress","=incomplete"]},"members":{"error":397}}]],
  ['mcp_list_tools', [{"required":["server_label","tools"],"fields":{"error":["null","string"],"server_label":["string"],"tools":["array"]},"members":{"tools":390}}]],
  ['message', [{"required":["content","role","status"],"fields":{"content":["array"],"phase":["=commentary","=final_answer","null"],"role":["=assistant","=critic","=developer","=discriminator","=system","=tool","=unknown","=user"],"status":["=completed","=in_progress","=incomplete"]}}]],
  ['program', [{"required":["call_id","code","fingerprint"],"fields":{"call_id":["string"],"code":["string"],"fingerprint":["string"]}}]],
  ['program_output', [{"required":["call_id","result","status"],"fields":{"call_id":["string"],"result":["string"],"status":["=completed","=incomplete"]}}]],
  ['reasoning', [{"required":["summary"],"fields":{"content":["array"],"encrypted_content":["null","string"],"status":["=completed","=in_progress","=incomplete"],"summary":["array"]},"members":{"content":151,"summary":152}}]],
  ['shell_call', [{"required":["action","call_id","environment","status"],"fields":{"action":["object"],"call_id":["string"],"caller":["null","object"],"created_by":["string"],"environment":["null","object"],"status":["=completed","=in_progress","=incomplete"]},"members":{"action":356,"caller":157,"environment":358}}]],
  ['shell_call_output', [{"required":["call_id","max_output_length","output","status"],"fields":{"call_id":["string"],"caller":["null","object"],"created_by":["string"],"max_output_length":["null","number"],"output":["array"],"status":["=completed","=in_progress","=incomplete"]},"members":{"caller":157,"output":365}}]],
  ['tool_search_call', [{"required":["arguments","call_id","execution","status"],"fields":{"arguments":["any"],"call_id":["null","string"],"created_by":["string"],"execution":["=client","=server"],"status":["=completed","=in_progress","=incomplete"]}}]],
  ['tool_search_output', [{"required":["call_id","execution","status","tools"],"fields":{"call_id":["null","string"],"created_by":["string"],"execution":["=client","=server"],"status":["=completed","=in_progress","=incomplete"],"tools":["array"]},"members":{"tools":354}}]],
  ['web_search_call', [{"required":["status"],"fields":{"action":["object"],"status":["=completed","=failed","=in_progress","=incomplete","=searching"],"results":["array","null"]},"members":{"action":105,"results":112}}]],
]);
const inputFields = new Map([
  ...itemFields,
  ['custom_tool_call', [{"required":["call_id","input","name","status"],"fields":{"async":["false","true"],"call_id":["string"],"caller":["null","object"],"created_by":["string"],"input":["string"],"name":["string"],"namespace":["string"],"status":["=completed","=in_progress","=incomplete"]},"members":{"caller":157}}]],
  ['custom_tool_call_output', [{"required":["call_id","output","status"],"fields":{"call_id":["string"],"caller":["null","object"],"created_by":["string"],"output":["array","string"],"status":["=completed","=in_progress","=incomplete"]},"members":{"caller":157}}]],
  ['mcp_call', [{"required":["arguments","name","server_label"],"fields":{"approval_request_id":["null","string"],"arguments":["string"],"error":["null","object","string"],"name":["string"],"output":["null","string"],"server_label":["string"],"status":["=calling","=completed","=failed","=in_progress","=incomplete"]},"members":{"error":398}}]],
  ['message', [{"required":["content","role","status"],"fields":{"content":["array"],"phase":["=commentary","=final_answer","null"],"role":["=assistant"],"status":["=completed","=in_progress","=incomplete"]}},{"required":["content","role"],"fields":{"content":["array"],"role":["=developer","=system","=user"],"status":["=completed","=in_progress","=incomplete"]}},{"required":["content","role","status"],"fields":{"content":["array"],"role":["=developer","=system","=user"],"status":["=completed","=in_progress","=incomplete"],"phase":["null"]}}]],
]);
const agentFields = new Map([
  ...inputFields,
  ['message', [{"required":["content","role","status"],"fields":{"content":["array"],"phase":["=commentary","=final_answer","null"],"role":["=assistant"],"status":["=completed","=in_progress","=incomplete"]}},{"required":["content","role"],"fields":{"content":["array"],"role":["=developer","=system","=user"],"status":["=completed","=in_progress","=incomplete"]}},{"required":["content","role","status"],"fields":{"content":["array"],"role":["=developer","=system","=user"],"status":["=completed","=in_progress","=incomplete"],"phase":["null"]}},{"required":["content","role","status"],"fields":{"agent":["null","object"],"content":["array"],"phase":["=commentary","=final_answer","null"],"role":["=assistant"],"status":["=completed","=in_progress","=incomplete"]},"members":{"agent":400}}]],
  ['multi_agent_call', [{"required":["action","arguments","call_id"],"fields":{"action":["=followup_task","=interrupt_agent","=list_agents","=send_message","=spawn_agent","=wait_agent"],"agent":["null","object"],"arguments":["string"],"call_id":["string"]},"members":{"agent":400}}]],
  ['multi_agent_call_output', [{"required":["action","call_id","output"],"fields":{"action":["=followup_task","=interrupt_agent","=list_agents","=send_message","=spawn_agent","=wait_agent"],"agent":["null","object"],"call_id":["string"],"output":["array"]},"members":{"agent":400}}]],
]);
const contentShapes = {"conversation":66,"generated":68,"submitted":70,"function_call_output":78,"custom_tool_call_output":79,"agent":82,"multi_agent_call_output":86,"file_search_call.queries":87,"file_search_call.results":95,"web_search_call.action":105,"web_search_call.results":112,"code_interpreter_call.outputs":119};
const contentNodes = [
  {"const":"explicit"},  // 0
  {"const":"30m"},  // 1
  {"const":"12h"},  // 2
  {"enum":["30m","12h"]},  // 3
  {"type":"object","properties":{"mode":0,"ttl":3},"required":["mode"],"additionalProperties":false},  // 4
  {"type":"string"},  // 5
  {"const":"input_text"},  // 6
  {"type":"object","properties":{"prompt_cache_breakpoint":4,"text":5,"type":6},"required":["text","type"],"additionalProperties":false},  // 7
  {"const":"low"},  // 8
  {"const":"high"},  // 9
  {"const":"auto"},  // 10
  {"const":"original"},  // 11
  {"enum":["low","high","auto","original"]},  // 12
  {"type":"null"},  // 13
  {"anyOf":[13,5]},  // 14
  {"const":"input_image"},  // 15
  {"type":"object","properties":{"detail":12,"file_id":14,"image_url":14,"prompt_cache_breakpoint":4,"type":15},"required":["detail","type"],"additionalProperties":false},  // 16
  {"enum":["low","high","auto"]},  // 17
  {"const":"input_file"},  // 18
  {"type":"object","properties":{"detail":17,"file_data":5,"file_id":14,"file_url":5,"filename":5,"prompt_cache_breakpoint":4,"type":18},"required":["type"],"additionalProperties":false},  // 19
  {"minLength":1},  // 20
  {"allOf":[5,20]},  // 21
  {"type":"number"},  // 22
  {"type":"integer","minimum":0},  // 23
  {"allOf":[22,23]},  // 24
  {"const":"file_citation"},  // 25
  {"type":"object","properties":{"file_id":21,"filename":21,"index":24,"type":25},"required":["file_id","filename","index","type"],"additionalProperties":false},  // 26
  {"type":"integer","minimum":1},  // 27
  {"allOf":[22,27]},  // 28
  {"const":"url_citation"},  // 29
  {"pattern":"^[A-Za-z][A-Za-z0-9+.-]*:[^\\x00-\\x20\\x7f]*(?![\\s\\S])","x-q4t-max-utf8-bytes":8192},  // 30
  {"allOf":[5,30]},  // 31
  {"type":"object","properties":{"end_index":28,"start_index":24,"title":5,"type":29,"url":31},"required":["end_index","start_index","title","type","url"],"additionalProperties":false},  // 32
  {"minLength":1,"pattern":"^[A-Za-z0-9_-]{1,128}(?![\\s\\S])"},  // 33
  {"allOf":[5,33]},  // 34
  {"minLength":1,"pattern":"^(?!\\.{1,2}$)[^\\\\:/\\x00-\\x1f\\x7f]+(?![\\s\\S])","x-q4t-max-utf8-bytes":1024},  // 35
  {"allOf":[5,35]},  // 36
  {"const":"container_file_citation"},  // 37
  {"type":"object","properties":{"container_id":34,"end_index":28,"file_id":34,"filename":36,"start_index":24,"type":37},"required":["container_id","end_index","file_id","filename","start_index","type"],"additionalProperties":false},  // 38
  {"const":"file_path"},  // 39
  {"type":"object","properties":{"file_id":21,"index":24,"type":39},"required":["file_id","index","type"],"additionalProperties":false},  // 40
  {"anyOf":[26,32,38,40]},  // 41
  {"type":"array","items":41},  // 42
  {"type":"array","items":22},  // 43
  {"type":"integer","minimum":0,"maximum":255},  // 44
  {"items":44},  // 45
  {"allOf":[43,45]},  // 46
  {"maximum":0},  // 47
  {"allOf":[22,47]},  // 48
  {"type":"object","properties":{"bytes":46,"logprob":48,"token":5},"required":["bytes","logprob","token"],"additionalProperties":false},  // 49
  {"type":"array","items":49},  // 50
  {"type":"object","properties":{"bytes":46,"logprob":48,"token":5,"top_logprobs":50},"required":["bytes","logprob","token","top_logprobs"],"additionalProperties":false},  // 51
  {"type":"array","items":51},  // 52
  {"const":"output_text"},  // 53
  {"type":"object","properties":{"annotations":42,"logprobs":52,"text":5,"type":53},"required":["annotations","text","type"],"additionalProperties":false},  // 54
  {"const":"refusal"},  // 55
  {"type":"object","properties":{"refusal":5,"type":55},"required":["refusal","type"],"additionalProperties":false},  // 56
  {"const":"text"},  // 57
  {"type":"object","properties":{"text":5,"type":57},"required":["text","type"],"additionalProperties":false},  // 58
  {"const":"summary_text"},  // 59
  {"type":"object","properties":{"text":5,"type":59},"required":["text","type"],"additionalProperties":false},  // 60
  {"const":"reasoning_text"},  // 61
  {"type":"object","properties":{"text":5,"type":61},"required":["text","type"],"additionalProperties":false},  // 62
  {"const":"computer_screenshot"},  // 63
  {"type":"object","properties":{"detail":12,"file_id":14,"image_url":14,"prompt_cache_breakpoint":4,"type":63},"required":["detail","file_id","image_url","type"],"additionalProperties":false},  // 64
  {"anyOf":[7,16,19,54,56,58,60,62,64]},  // 65
  {"type":"array","items":65},  // 66
  {"anyOf":[54,56]},  // 67
  {"type":"array","items":67},  // 68
  {"anyOf":[7,16,19]},  // 69
  {"type":"array","items":69},  // 70
  {"anyOf":[13,4]},  // 71
  {"type":"object","properties":{"prompt_cache_breakpoint":71,"text":5,"type":6},"required":["text","type"],"additionalProperties":false},  // 72
  {"anyOf":[13,8,9,10,11]},  // 73
  {"type":"object","properties":{"detail":73,"file_id":14,"image_url":14,"prompt_cache_breakpoint":71,"type":15},"required":["type"],"additionalProperties":false},  // 74
  {"type":"object","properties":{"detail":17,"file_data":14,"file_id":14,"file_url":14,"filename":14,"prompt_cache_breakpoint":71,"type":18},"required":["type"],"additionalProperties":false},  // 75
  {"anyOf":[72,74,75]},  // 76
  {"type":"array","items":76},  // 77
  {"anyOf":[5,77]},  // 78
  {"anyOf":[5,70]},  // 79
  {"type":"object","properties":{"annotations":42,"logprobs":52,"text":5,"type":53},"required":["annotations","text","type","logprobs"],"additionalProperties":false},  // 80
  {"anyOf":[80,56]},  // 81
  {"type":"array","items":81},  // 82
  {"anyOf":[26,32,38]},  // 83
  {"type":"array","items":83},  // 84
  {"type":"object","properties":{"annotations":84,"text":5,"type":53},"required":["text","type"],"additionalProperties":false},  // 85
  {"type":"array","items":85},  // 86
  {"type":"array","items":5},  // 87
  {"const":false},  // 88
  {"const":true},  // 89
  {"anyOf":[5,22,88,89]},  // 90
  {"type":"object","properties":{},"required":[],"additionalProperties":90},  // 91
  {"anyOf":[13,91]},  // 92
  {"type":"object","properties":{"attributes":92,"file_id":5,"filename":5,"score":22,"text":5},"required":[],"additionalProperties":false},  // 93
  {"type":"array","items":93},  // 94
  {"anyOf":[13,94]},  // 95
  {"const":"url"},  // 96
  {"type":"object","properties":{"type":96,"url":5},"required":["type","url"],"additionalProperties":false},  // 97
  {"type":"array","items":97},  // 98
  {"const":"search"},  // 99
  {"type":"object","properties":{"queries":87,"query":5,"sources":98,"type":99},"required":["type"],"additionalProperties":false},  // 100
  {"const":"open_page"},  // 101
  {"type":"object","properties":{"type":101,"url":14},"required":["type"],"additionalProperties":false},  // 102
  {"const":"find_in_page"},  // 103
  {"type":"object","properties":{"pattern":5,"type":103,"url":5},"required":["pattern","type","url"],"additionalProperties":false},  // 104
  {"anyOf":[100,102,104]},  // 105
  {"const":"image_result"},  // 106
  {"anyOf":[5,13]},  // 107
  {"type":"integer"},  // 108
  {"anyOf":[108,13]},  // 109
  {"type":"object","properties":{"type":106,"image_url":5,"source_website_url":5,"thumbnail_url":107,"caption":107,"image_width":109,"image_height":109,"thumbnail_width":109,"thumbnail_height":109},"required":["type","image_url","source_website_url"],"additionalProperties":false},  // 110
  {"type":"array","items":110},  // 111
  {"anyOf":[111,13]},  // 112
  {"const":"logs"},  // 113
  {"type":"object","properties":{"logs":5,"type":113},"required":["logs","type"],"additionalProperties":false},  // 114
  {"const":"image"},  // 115
  {"type":"object","properties":{"type":115,"url":5},"required":["type","url"],"additionalProperties":false},  // 116
  {"anyOf":[114,116]},  // 117
  {"type":"array","items":117},  // 118
  {"anyOf":[13,118]},  // 119
  {"const":"left"},  // 120
  {"const":"right"},  // 121
  {"const":"wheel"},  // 122
  {"const":"back"},  // 123
  {"const":"forward"},  // 124
  {"enum":["left","right","wheel","back","forward"]},  // 125
  {"anyOf":[13,87]},  // 126
  {"const":"click"},  // 127
  {"type":"object","properties":{"button":125,"keys":126,"type":127,"x":22,"y":22},"required":["button","type","x","y"],"additionalProperties":false},  // 128
  {"const":"double_click"},  // 129
  {"type":"object","properties":{"keys":126,"type":129,"x":22,"y":22},"required":["keys","type","x","y"],"additionalProperties":false},  // 130
  {"type":"object","properties":{"x":22,"y":22},"required":["x","y"],"additionalProperties":false},  // 131
  {"type":"array","items":131},  // 132
  {"const":"drag"},  // 133
  {"type":"object","properties":{"keys":126,"path":132,"type":133},"required":["path","type"],"additionalProperties":false},  // 134
  {"const":"keypress"},  // 135
  {"type":"object","properties":{"keys":87,"type":135},"required":["keys","type"],"additionalProperties":false},  // 136
  {"const":"move"},  // 137
  {"type":"object","properties":{"keys":126,"type":137,"x":22,"y":22},"required":["type","x","y"],"additionalProperties":false},  // 138
  {"const":"screenshot"},  // 139
  {"type":"object","properties":{"type":139},"required":["type"],"additionalProperties":false},  // 140
  {"const":"scroll"},  // 141
  {"type":"object","properties":{"keys":126,"scroll_x":22,"scroll_y":22,"type":141,"x":22,"y":22},"required":["scroll_x","scroll_y","type","x","y"],"additionalProperties":false},  // 142
  {"const":"type"},  // 143
  {"type":"object","properties":{"text":5,"type":143},"required":["text","type"],"additionalProperties":false},  // 144
  {"const":"wait"},  // 145
  {"type":"object","properties":{"type":145},"required":["type"],"additionalProperties":false},  // 146
  {"anyOf":[128,130,134,136,138,140,142,144,146]},  // 147
  {"type":"array","items":147},  // 148
  {"type":"object","properties":{"code":14,"id":5,"message":14},"required":["id"],"additionalProperties":false},  // 149
  {"type":"array","items":149},  // 150
  {"type":"array","items":62},  // 151
  {"type":"array","items":60},  // 152
  {"const":"direct"},  // 153
  {"type":"object","properties":{"type":153},"required":["type"],"additionalProperties":false},  // 154
  {"const":"program"},  // 155
  {"type":"object","properties":{"caller_id":5,"type":155},"required":["caller_id","type"],"additionalProperties":false},  // 156
  {"anyOf":[13,154,156]},  // 157
  {"type":"object","properties":{"file_id":5,"image_url":5,"type":63},"required":["type"],"additionalProperties":false},  // 158
  {"const":"programmatic"},  // 159
  {"enum":["direct","programmatic"]},  // 160
  {"type":"array","items":160},  // 161
  {"anyOf":[13,161]},  // 162
  {"enum":[false,true]},  // 163
  {},  // 164
  {"type":"object","properties":{},"required":[],"additionalProperties":164},  // 165
  {"anyOf":[13,165]},  // 166
  {"anyOf":[13,88,89]},  // 167
  {"const":"function"},  // 168
  {"type":"object","properties":{"allowed_callers":162,"async":163,"defer_loading":163,"description":14,"name":5,"output_schema":166,"parameters":166,"strict":167,"type":168},"required":["name","parameters","strict","type"],"additionalProperties":false},  // 169
  {"const":"eq"},  // 170
  {"const":"ne"},  // 171
  {"const":"gt"},  // 172
  {"const":"gte"},  // 173
  {"const":"lt"},  // 174
  {"const":"lte"},  // 175
  {"const":"in"},  // 176
  {"const":"nin"},  // 177
  {"enum":["eq","ne","gt","gte","lt","lte","in","nin"]},  // 178
  {"anyOf":[5,22]},  // 179
  {"type":"array","items":179},  // 180
  {"anyOf":[5,22,88,89,180]},  // 181
  {"type":"object","properties":{"key":5,"type":178,"value":181},"required":["key","type","value"],"additionalProperties":false},  // 182
  {"type":"array","items":164},  // 183
  {"const":"and"},  // 184
  {"const":"or"},  // 185
  {"enum":["and","or"]},  // 186
  {"type":"object","properties":{"filters":183,"type":186},"required":["filters","type"],"additionalProperties":false},  // 187
  {"anyOf":[13,182,187]},  // 188
  {"type":"object","properties":{"embedding_weight":22,"text_weight":22},"required":["embedding_weight","text_weight"],"additionalProperties":false},  // 189
  {"const":"default-2024-11-15"},  // 190
  {"enum":["auto","default-2024-11-15"]},  // 191
  {"type":"object","properties":{"hybrid_search":189,"ranker":191,"score_threshold":22},"required":[],"additionalProperties":false},  // 192
  {"const":"file_search"},  // 193
  {"type":"object","properties":{"filters":188,"max_num_results":22,"ranking_options":192,"type":193,"vector_store_ids":87},"required":["type","vector_store_ids"],"additionalProperties":false},  // 194
  {"const":"computer"},  // 195
  {"type":"object","properties":{"type":195},"required":["type"],"additionalProperties":false},  // 196
  {"const":"windows"},  // 197
  {"const":"mac"},  // 198
  {"const":"linux"},  // 199
  {"const":"ubuntu"},  // 200
  {"const":"browser"},  // 201
  {"enum":["windows","mac","linux","ubuntu","browser"]},  // 202
  {"const":"computer_use_preview"},  // 203
  {"type":"object","properties":{"display_height":22,"display_width":22,"environment":202,"type":203},"required":["display_height","display_width","environment","type"],"additionalProperties":false},  // 204
  {"type":"boolean"},  // 205
  {"type":"string","minLength":1,"pattern":"^(?=[A-Za-z0-9.-]{1,253}(?![\\s\\S]))[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\\.?(?![\\s\\S])"},  // 206
  {"type":"array","maxItems":100,"items":206},  // 207
  {"anyOf":[207,13]},  // 208
  {"type":"object","properties":{"allowed_domains":208,"blocked_domains":208},"required":[],"additionalProperties":false},  // 209
  {"anyOf":[209,13]},  // 210
  {"const":"medium"},  // 211
  {"enum":["low","high","medium"]},  // 212
  {"const":"web_search"},  // 213
  {"const":"web_search_2025_08_26"},  // 214
  {"enum":["web_search","web_search_2025_08_26"]},  // 215
  {"const":"approximate"},  // 216
  {"type":"string","pattern":"^[^\\r\\n\\u0000]*(?![\\s\\S])","x-q4t-max-utf8-bytes":256},  // 217
  {"anyOf":[217,13]},  // 218
  {"type":"string","pattern":"^[A-Z]{2}(?![\\s\\S])"},  // 219
  {"anyOf":[219,13]},  // 220
  {"type":"object","properties":{"type":216,"city":218,"country":220,"region":218,"timezone":218},"required":[],"additionalProperties":false},  // 221
  {"anyOf":[221,13]},  // 222
  {"enum":["default","unlimited"]},  // 223
  {"enum":["text","image"]},  // 224
  {"type":"array","minItems":1,"maxItems":2,"uniqueItems":true,"items":224},  // 225
  {"type":"integer","minimum":1,"maximum":128},  // 226
  {"type":"object","properties":{"max_results":226,"caption":205},"required":[],"additionalProperties":false},  // 227
  {"required":["image_settings"]},  // 228
  {"contains":115},  // 229
  {"required":["search_content_types"],"properties":{"search_content_types":229}},  // 230
  {"if":228,"then":230},  // 231
  {"type":"object","properties":{"external_web_access":205,"filters":210,"search_context_size":212,"type":215,"user_location":222,"return_token_budget":223,"search_content_types":225,"image_settings":227},"required":["type"],"additionalProperties":false,"allOf":[231]},  // 232
  {"const":"1g"},  // 233
  {"const":"4g"},  // 234
  {"const":"16g"},  // 235
  {"const":"64g"},  // 236
  {"anyOf":[13,233,234,235,236]},  // 237
  {"const":"disabled"},  // 238
  {"type":"object","properties":{"type":238},"required":["type"],"additionalProperties":false},  // 239
  {"type":"object","properties":{"domain":5,"name":5,"value":5},"required":["domain","name","value"],"additionalProperties":false},  // 240
  {"type":"array","items":240},  // 241
  {"const":"allowlist"},  // 242
  {"type":"object","properties":{"allowed_domains":87,"domain_secrets":241,"type":242},"required":["allowed_domains","type"],"additionalProperties":false},  // 243
  {"anyOf":[239,243]},  // 244
  {"const":"skill_reference"},  // 245
  {"type":"object","properties":{"skill_id":5,"type":245,"version":5},"required":["skill_id","type"],"additionalProperties":false},  // 246
  {"const":"application/zip"},  // 247
  {"const":"base64"},  // 248
  {"type":"object","properties":{"data":5,"media_type":247,"type":248},"required":["data","media_type","type"],"additionalProperties":false},  // 249
  {"const":"inline"},  // 250
  {"type":"object","properties":{"description":5,"name":5,"source":249,"type":250},"required":["description","name","source","type"],"additionalProperties":false},  // 251
  {"anyOf":[246,251]},  // 252
  {"type":"array","items":252},  // 253
  {"const":"container_auto"},  // 254
  {"type":"object","properties":{"file_ids":87,"memory_limit":237,"network_policy":244,"skills":253,"type":254},"required":["type"],"additionalProperties":false},  // 255
  {"type":"object","properties":{"description":5,"name":5,"path":5},"required":["description","name","path"],"additionalProperties":false},  // 256
  {"type":"array","items":256},  // 257
  {"const":"local"},  // 258
  {"type":"object","properties":{"skills":257,"type":258},"required":["type"],"additionalProperties":false},  // 259
  {"const":"container_reference"},  // 260
  {"type":"object","properties":{"container_id":5,"type":260},"required":["container_id","type"],"additionalProperties":false},  // 261
  {"anyOf":[13,255,259,261]},  // 262
  {"const":"shell"},  // 263
  {"type":"object","properties":{"allowed_callers":162,"environment":262,"type":263},"required":["type"],"additionalProperties":false},  // 264
  {"type":"object","properties":{"type":57},"required":["type"],"additionalProperties":false},  // 265
  {"const":"lark"},  // 266
  {"const":"regex"},  // 267
  {"enum":["lark","regex"]},  // 268
  {"const":"grammar"},  // 269
  {"type":"object","properties":{"definition":5,"syntax":268,"type":269},"required":["definition","syntax","type"],"additionalProperties":false},  // 270
  {"anyOf":[265,270]},  // 271
  {"const":"custom"},  // 272
  {"type":"object","properties":{"allowed_callers":162,"async":163,"defer_loading":163,"description":5,"format":271,"name":5,"type":272},"required":["name","type"],"additionalProperties":false},  // 273
  {"const":"server"},  // 274
  {"const":"client"},  // 275
  {"enum":["server","client"]},  // 276
  {"const":"tool_search"},  // 277
  {"type":"object","properties":{"description":14,"execution":276,"parameters":164,"type":277},"required":["type"],"additionalProperties":false},  // 278
  {"type":"array","items":224},  // 279
  {"const":"web_search_preview"},  // 280
  {"const":"web_search_preview_2025_03_11"},  // 281
  {"enum":["web_search_preview","web_search_preview_2025_03_11"]},  // 282
  {"type":"object","properties":{"type":216,"city":218,"country":220,"region":218,"timezone":218},"required":["type"],"additionalProperties":false},  // 283
  {"anyOf":[283,13]},  // 284
  {"type":"object","properties":{"search_content_types":279,"search_context_size":212,"type":282,"user_location":284},"required":["type"],"additionalProperties":false},  // 285
  {"const":"apply_patch"},  // 286
  {"type":"object","properties":{"allowed_callers":162,"type":286},"required":["type"],"additionalProperties":false},  // 287
  {"type":"object","properties":{"read_only":163,"tool_names":87},"required":[],"additionalProperties":false},  // 288
  {"anyOf":[13,87,288]},  // 289
  {"const":"connector_dropbox"},  // 290
  {"const":"connector_gmail"},  // 291
  {"const":"connector_googlecalendar"},  // 292
  {"const":"connector_googledrive"},  // 293
  {"const":"connector_microsoftteams"},  // 294
  {"const":"connector_outlookcalendar"},  // 295
  {"const":"connector_outlookemail"},  // 296
  {"const":"connector_sharepoint"},  // 297
  {"enum":["connector_dropbox","connector_gmail","connector_googlecalendar","connector_googledrive","connector_microsoftteams","connector_outlookcalendar","connector_outlookemail","connector_sharepoint"]},  // 298
  {"type":"object","properties":{},"required":[],"additionalProperties":5},  // 299
  {"anyOf":[13,299]},  // 300
  {"const":"always"},  // 301
  {"const":"never"},  // 302
  {"type":"object","properties":{"always":288,"never":288},"required":[],"additionalProperties":false},  // 303
  {"anyOf":[13,301,302,303]},  // 304
  {"const":"mcp"},  // 305
  {"type":"object","properties":{"allowed_callers":162,"allowed_tools":289,"authorization":5,"connector_id":298,"defer_loading":163,"headers":300,"require_approval":304,"server_description":5,"server_label":5,"server_url":5,"tunnel_id":5,"type":305},"required":["server_label","type"],"additionalProperties":false},  // 306
  {"type":"object","properties":{"file_ids":87,"memory_limit":237,"network_policy":244,"type":10},"required":["type"],"additionalProperties":false},  // 307
  {"anyOf":[5,307]},  // 308
  {"const":"code_interpreter"},  // 309
  {"type":"object","properties":{"allowed_callers":162,"container":308,"type":309},"required":["container","type"],"additionalProperties":false},  // 310
  {"const":"programmatic_tool_calling"},  // 311
  {"type":"object","properties":{"type":311},"required":["type"],"additionalProperties":false},  // 312
  {"const":"generate"},  // 313
  {"const":"edit"},  // 314
  {"enum":["auto","generate","edit"]},  // 315
  {"const":"transparent"},  // 316
  {"const":"opaque"},  // 317
  {"enum":["auto","transparent","opaque"]},  // 318
  {"anyOf":[13,8,9]},  // 319
  {"type":"object","properties":{"file_id":5,"image_url":5},"required":[],"additionalProperties":false},  // 320
  {"const":"gpt-image-1"},  // 321
  {"const":"gpt-image-1-mini"},  // 322
  {"const":"gpt-image-2"},  // 323
  {"const":"gpt-image-2-2026-04-21"},  // 324
  {"const":"gpt-image-2.5-sunburst"},  // 325
  {"const":"gpt-image-2.5-sunburst-2026-09-08"},  // 326
  {"const":"gpt-image-2.5-flare"},  // 327
  {"const":"gpt-image-2.5-flare-2026-09-08"},  // 328
  {"const":"gpt-image-1.5"},  // 329
  {"const":"chatgpt-image-latest"},  // 330
  {"anyOf":[5,321,322,323,324,325,326,327,328,329,330]},  // 331
  {"enum":["low","auto"]},  // 332
  {"const":"png"},  // 333
  {"const":"webp"},  // 334
  {"const":"jpeg"},  // 335
  {"enum":["png","webp","jpeg"]},  // 336
  {"const":"xhigh"},  // 337
  {"const":"max"},  // 338
  {"enum":["low","high","auto","medium","xhigh","max"]},  // 339
  {"const":"1024x1024"},  // 340
  {"const":"1024x1536"},  // 341
  {"const":"1536x1024"},  // 342
  {"anyOf":[10,5,340,341,342]},  // 343
  {"const":"image_generation"},  // 344
  {"type":"object","properties":{"action":315,"background":318,"input_fidelity":319,"input_image_mask":320,"model":331,"moderation":332,"output_compression":22,"output_format":336,"partial_images":22,"quality":339,"size":343,"type":344},"required":["type"],"additionalProperties":false},  // 345
  {"const":"local_shell"},  // 346
  {"type":"object","properties":{"type":346},"required":["type"],"additionalProperties":false},  // 347
  {"type":"object","properties":{"allowed_callers":162,"async":163,"defer_loading":163,"description":14,"name":5,"output_schema":166,"parameters":164,"strict":167,"type":168},"required":["name","type"],"additionalProperties":false},  // 348
  {"anyOf":[273,348]},  // 349
  {"type":"array","items":349},  // 350
  {"const":"namespace"},  // 351
  {"type":"object","properties":{"description":5,"name":5,"tools":350,"type":351},"required":["description","name","tools","type"],"additionalProperties":false},  // 352
  {"anyOf":[169,194,196,204,232,264,273,278,285,287,306,310,312,345,347,352]},  // 353
  {"type":"array","items":353},  // 354
  {"anyOf":[13,22]},  // 355
  {"type":"object","properties":{"commands":87,"max_output_length":355,"timeout_ms":355},"required":["commands","max_output_length","timeout_ms"],"additionalProperties":false},  // 356
  {"type":"object","properties":{"type":258},"required":["type"],"additionalProperties":false},  // 357
  {"anyOf":[13,357,261]},  // 358
  {"const":"timeout"},  // 359
  {"type":"object","properties":{"type":359},"required":["type"],"additionalProperties":false},  // 360
  {"const":"exit"},  // 361
  {"type":"object","properties":{"exit_code":22,"type":361},"required":["exit_code","type"],"additionalProperties":false},  // 362
  {"anyOf":[360,362]},  // 363
  {"type":"object","properties":{"created_by":5,"outcome":363,"stderr":5,"stdout":5},"required":["outcome","stderr","stdout"],"additionalProperties":false},  // 364
  {"type":"array","items":364},  // 365
  {"const":"create_file"},  // 366
  {"type":"object","properties":{"diff":5,"path":5,"type":366},"required":["diff","path","type"],"additionalProperties":false},  // 367
  {"const":"delete_file"},  // 368
  {"type":"object","properties":{"path":5,"type":368},"required":["path","type"],"additionalProperties":false},  // 369
  {"const":"update_file"},  // 370
  {"type":"object","properties":{"diff":5,"path":5,"type":370},"required":["diff","path","type"],"additionalProperties":false},  // 371
  {"anyOf":[367,369,371]},  // 372
  {"const":"input"},  // 373
  {"const":"output"},  // 374
  {"const":"unknown"},  // 375
  {"enum":["input","output","unknown"]},  // 376
  {"type":"object","properties":{"categories":87,"moderation_stage":376},"required":["categories","moderation_stage"],"additionalProperties":false},  // 377
  {"type":"object","properties":{"code":14,"message":5,"moderation_details":377,"param":14,"type":5},"required":["code","message","param","type"],"additionalProperties":false},  // 378
  {"const":"none"},  // 379
  {"const":"minimal"},  // 380
  {"anyOf":[13,8,9,211,337,338,379,380]},  // 381
  {"type":"object","properties":{"effort":381},"required":[],"additionalProperties":false},  // 382
  {"const":"json_schema"},  // 383
  {"type":"object","properties":{"description":5,"name":5,"schema":165,"strict":167,"type":383},"required":["name","schema","type"],"additionalProperties":false},  // 384
  {"anyOf":[265,384]},  // 385
  {"type":"object","properties":{"format":385},"required":["format"],"additionalProperties":false},  // 386
  {"const":"exec"},  // 387
  {"type":"object","properties":{"command":87,"env":299,"timeout_ms":355,"type":387,"user":14,"working_directory":14},"required":["command","env","type"],"additionalProperties":false},  // 388
  {"type":"object","properties":{"annotations":164,"description":14,"input_schema":164,"name":5},"required":["input_schema","name"],"additionalProperties":false},  // 389
  {"type":"array","items":389},  // 390
  {"const":"mcp_protocol_error"},  // 391
  {"type":"object","properties":{"code":22,"message":5,"type":391},"required":["code","message","type"],"additionalProperties":false},  // 392
  {"const":"mcp_tool_execution_error"},  // 393
  {"type":"object","properties":{"content":164,"type":393},"required":["content","type"],"additionalProperties":false},  // 394
  {"const":"http_error"},  // 395
  {"type":"object","properties":{"code":22,"message":5,"type":395},"required":["code","message","type"],"additionalProperties":false},  // 396
  {"anyOf":[13,392,394,396]},  // 397
  {"anyOf":[397,5]},  // 398
  {"type":"object","properties":{"agent_name":5},"required":["agent_name"],"additionalProperties":false},  // 399
  {"anyOf":[13,399]},  // 400
];
// END generated conversation shapes

function itemValue(value, allowed) {
  if (allowed.includes('any')) return true;
  if (typeof value === 'string')
    return allowed.includes('string') || (value.length > 0 && allowed.includes('nonempty_string')) ||
      allowed.includes('='+value);
  if (typeof value === 'boolean')
    return allowed.includes('boolean') || allowed.includes(String(value));
  return allowed.includes(value === null ? 'null' : Array.isArray(value) ? 'array' : typeof value);
}

function conversationItemsPath(id) {
  if (!inputId(id) || !/^conv_.+/.test(id)) throw new TypeError('Invalid conversation ID');
  return '/conversations/'+id+'/items';
}

/** Read one known item. A read cannot confirm an unacknowledged write. */
export async function readConversationItem(client, conversationId, itemId, options = {}) {
  const {include = [], signal, exactFileSearch = false, ...extra} = options;
  if (Object.keys(extra).length || !inputId(itemId) || typeof exactFileSearch !== 'boolean' ||
      !Array.isArray(include) || ![...include].every(k => text(k, 128) && k))
    throw new TypeError('Invalid conversation item request');
  const path = conversationItemsPath(conversationId)+'/'+itemId;
  const [row, selected, rounded, finish] = await historyGet(client, path, {}, include, signal, false, exactFileSearch);
  if (row.id !== itemId) throw new TypeError('Unexpected conversation item');
  checkHistoryItem(row, selected, itemFields, rounded);
  finish();
  return row;
}

/** Supply all processed IDs in reading order. Do not advance on failure. */
export async function readConversationItemPage(client, conversationId, options = {}) {
  const {processedIds = [], order = 'desc', limit = 20, include = [], signal,
    exactFileSearch = false, ...extra} = options;
  if (Object.keys(extra).length)
    throw new TypeError('Invalid conversation page options');
  return historyPage(client, conversationItemsPath(conversationId), processedIds,
    {order, limit, include, beta:false, multiAgent:false, exactFileSearch, signal});
}

function historyData(value, image) {
  let offset = 0;
  if (value.startsWith('data:')) {
    const end = value.indexOf(',');
    if (end < 0 || end > 320) return false;
    const header = value.slice(5, end);
    if (image) {
      if (!/^image\/(png|jpeg|gif|webp);base64$/.test(header)) return false;
    } else {
      const mime = /^([a-z0-9+.-]+\/[a-z0-9+.-]+)(?:;charset=utf-8)?;base64$/i.exec(header);
      if (!mime || mime[1].length > 255) return false;
    }
    offset = end + 1;
  }
  const length = value.length - offset;
  if (!length) return !image;
  // Check alphabet and unused bits in place, without materialising a second attachment.
  const encoded = /[A-Za-z0-9+/]*={0,2}$/y;
  encoded.lastIndex = offset;
  if (length % 4 || !encoded.test(value)) return false;
  if (value.endsWith('==')) return 'AQgw'.includes(value.at(-3));
  return !value.endsWith('=') || 'AEIMQUYcgkosw048'.includes(value.at(-2));
}

function historyMedia(part, mask, functionResult) {
  // Stored Responses function results can also appear in a bound conversation.
  const supplied = k => Object.hasOwn(part, k) && !(functionResult && part[k] === null);
  const image = part.type === 'input_image';
  const fields = image ? ['image_url','file_id'] : ['file_data','file_id','file_url'];
  const allowed = [...fields, 'type', 'detail', 'prompt_cache_breakpoint'];
  if (!image) allowed.push('filename');
  if (Object.keys(part).some(k => !allowed.includes(k))) return false;
  if (supplied('prompt_cache_breakpoint')) {
    const point = part.prompt_cache_breakpoint;
    if (!record(point) || Object.keys(point).some(k => !['mode','ttl'].includes(k)) ||
        point.mode !== 'explicit' || (Object.hasOwn(point, 'ttl') && !['30m','12h'].includes(point.ttl)))
      return false;
  }
  if (image) {
    if ((!functionResult || Object.hasOwn(part, 'detail')) &&
        !['auto','low','high','original'].includes(part.detail)) return false;
  } else {
    if (Object.hasOwn(part, 'detail') && !['auto','high','low'].includes(part.detail)) return false;
    if (supplied('filename') && (!uploadText(part.filename, 1024) ||
        /[\x00-\x1f\x7f]/.test(part.filename))) return false;
    if (['file_data','file_url'].some(k => supplied(k) && typeof part[k] !== 'string')) return false;
  }
  if (image && mask && part.file_id == null) return part.image_url === null;
  return historyMediaSource(part, fields, image);
}

function historyMediaSource(part, fields, image) {
  const selected = fields.filter(k => part[k] != null);
  if (selected.length !== 1) return false;
  const value = part[selected[0]];
  if (typeof value !== 'string') return false;
  if (selected[0] === 'file_id') return inputId(value);
  if (selected[0] === 'file_url' || (image && /^https?:\/\//.test(value))) {
    const authority = /^https?:\/\/([^/?#]+)/.exec(value);
    return !!authority && !authority[1].includes('@') && value.length <= 8192 &&
      uploadText(value, 8192) && !/[\x00-\x20\x7f\\]/.test(value);
  }
  return historyData(value, image);
}

const historyRecords = value => Array.isArray(value) && value.every(record);

function contentMatches(value, index, rounded, inexact = false) {
  const node = contentNodes[index];
  if (!Object.keys(node).length) return true; // Opaque application JSON.
  if (Object.hasOwn(node,'const')) return value === node.const;
  if (node.enum && !node.enum.includes(value)) return false;
  if (node.anyOf && !node.anyOf.some(i => contentMatches(value,i,rounded,inexact))) return false;
  if (node.allOf && !node.allOf.every(i => contentMatches(value,i,rounded,inexact))) return false;
  if (node.if != null)
    return !contentMatches(value,node.if,rounded,inexact) || contentMatches(value,node.then,rounded,inexact);
  if (record(value)) {
    if ((node.type && node.type !== 'object') || node.required?.some(k => !Object.hasOwn(value,k))) return false;
    const props = node.properties ?? {};
    const keys = rounded.get(value);
    if (Object.hasOwn(props,'type') && Object.hasOwn(value,'type') &&
        !contentMatches(value.type,props.type,rounded)) return false;
    return Object.keys(value).every(k => {
      if (k === 'type' && Object.hasOwn(props,k)) return true;
      const rule = Object.hasOwn(props,k) ? props[k] : node.additionalProperties;
      return rule !== false && !/[\uD800-\uDFFF]/u.test(k) &&
        (rule == null || contentMatches(value[k],rule,rounded,keys?.has(k)));
    });
  }
  if (Array.isArray(value)) {
    if ((node.type && node.type !== 'array') || value.length < (node.minItems ?? 0) ||
        value.length > (node.maxItems ?? Infinity)) return false;
    const matches = rule => (v,i) => contentMatches(v,rule,rounded,rounded.get(value)?.has(String(i)));
    return (node.items == null || value.every(matches(node.items))) &&
      (!node.uniqueItems || new Set(value).size === value.length) &&
      (node.contains == null || value.some(matches(node.contains)));
  }
  if (typeof value === 'string') {
    if ((node.type && node.type !== 'string') || (node.minLength && !value) ||
        /[\uD800-\uDFFF]/u.test(value)) return false;
    const limit = node['x-q4t-max-utf8-bytes'];
    if (limit != null && Buffer.byteLength(value) > limit) return false;
    return !node.pattern || new RegExp(node.pattern,'u').test(value);
  }
  if (typeof value === 'number') {
    // Attribute values are numbers even if the customer chose an integer
    // field name. Only integer schemas require an exact integer token.
    if (inexact && (value === 0 || node.type === 'integer')) return false;
    if (node.type === 'integer' ? !Number.isSafeInteger(value) : node.type && node.type !== 'number') return false;
    return Number.isFinite(value) && value >= (node.minimum ?? -Infinity) && value <= (node.maximum ?? Infinity);
  }
  return (value === null && (!node.type || node.type === 'null')) ||
    (typeof value === 'boolean' && (!node.type || node.type === 'boolean'));
}

// As with compact input, inspect the embedded object without replacing its
// spelling or treating its numeric fields as application timestamps.
function checkAgentArguments(source) {
  function number(_, spelling) {
    if (typeof spelling !== 'string' || spelling.length > 16384) {
      throw new TypeError('Invalid agent argument number');
    }
    return true;
  }
  const value = decodeResponseObject(source, new Set(), number);
  let remaining = 65536, stringBytes = 16 << 20;
  function visit(item, depth) {
    if (--remaining < 0) throw new TypeError('Too many agent argument values');
    if (typeof item === 'string') {
      stringBytes -= Buffer.byteLength(item);
      if (stringBytes < 0 || /[\uD800-\uDFFF]/u.test(item)) {
        throw new TypeError('Invalid agent argument string');
      }
    } else if (item !== null && typeof item === 'object') {
      if (depth >= 64) throw new TypeError('Excessive agent argument depth');
      if (Array.isArray(item)) {
        for (const child of item) visit(child, depth+1);
      } else {
        for (const name of Object.keys(item)) {
          visit(name, depth+1);
          visit(item[name], depth+1);
        }
      }
    }
  }
  visit(value, 0);
}

function checkHistoryItem(row, selected, profiles, rounded) {
  const matches = shape => shape.required.every(k => Object.hasOwn(row, k)) &&
    Object.entries(row).every(([k,v]) => k === 'id' || k === 'type' ||
      Object.hasOwn(shape.fields,k) && itemValue(v,shape.fields[k])) &&
    Object.entries(shape.members ?? {}).every(([k,i]) => !Object.hasOwn(row,k) ||
      contentMatches(row[k],i,rounded,rounded.get(row)?.has(k)));
  if (!profiles.get(row.type)?.some(matches) ||
      (row.type === 'mcp_approval_response' && row.request_id !== row.approval_request_id))
    throw new TypeError('Unexpected history item');
  if (row.type === 'multi_agent_call' || row.type === 'multi_agent_call_output') {
    if (!row.call_id || !text(row.call_id, 256) || Buffer.byteLength(row.call_id) > 256) {
      throw new TypeError('Invalid agent history call ID');
    }
    if (row.type === 'multi_agent_call') checkAgentArguments(row.arguments);
  }
  checkHistoryProjection(row, selected, profiles === itemFields, rounded);
}

function checkHistoryProjection(row, selected, conversation, rounded) {
  // Some fields become null, others are removed. Selection does not
  // imply that a stored value exists.
  const kind = row.type;
  if (['file_search_call','web_search_call','code_interpreter_call'].includes(kind)) {
    const field = kind === 'code_interpreter_call' ? 'outputs' : 'results';
    const value = row[field];
    const selector = kind + '.' + field;
    if (value != null && !selected.has(selector)) throw new TypeError('Unexpected history projection');
    if (kind === 'web_search_call' && Object.hasOwn(row, 'action')) {
      const action = row.action;
      if (Object.hasOwn(action, 'sources') && !selected.has('web_search_call.action.sources'))
        throw new TypeError('Unexpected history sources');
    }
  } else if (kind === 'reasoning') {
    if (row.encrypted_content != null && (!selected.has('reasoning.encrypted_content') ||
        typeof row.encrypted_content !== 'string')) throw new TypeError('Unexpected history reasoning');
  } else if (kind === 'computer_call_output') {
    // The item schema has checked the screenshot and its string fields.
    // Projection removes a hidden URL entirely, but never hides a file ID.
    const output = row.output;
    if (!selected.has('computer_call_output.output.image_url')) {
      if (Object.hasOwn(output, 'image_url')) throw new TypeError('Unexpected history screenshot');
      if (!Object.hasOwn(output, 'file_id')) return;
    }
    if (!historyMediaSource(output, ['image_url','file_id'], true))
      throw new TypeError('Unexpected history screenshot');
  }

  // ProjectStoredItem masks message URLs only. Never parse application strings.
  const message = kind === 'message';
  if (!message && !['function_call_output','custom_tool_call_output','multi_agent_call_output'].includes(kind)) return;
  const mask = message && !selected.has('message.input_image.image_url');
  const parts = message ? row.content : row.output;
  if (typeof parts === 'string') return;
  if (!Array.isArray(parts)) throw new TypeError('Unexpected history content');
  let submitted = false, generated = false;
  for (const part of parts) {
    if (!record(part) || typeof part.type !== 'string' || !part.type)
      throw new TypeError('Unexpected history part');
    submitted ||= ['input_text','input_image','input_file'].includes(part.type);
    generated ||= ['output_text','refusal'].includes(part.type);
    // Accept old pages without logprobs as well as the current empty array.
    if (Object.hasOwn(part, 'logprobs') && (!message || part.type !== 'output_text' ||
        !historyRecords(part.logprobs) || (part.logprobs.length && !selected.has('message.output_text.logprobs'))))
      throw new TypeError('Unexpected history logprobs');
    if (part.type === 'input_image' || part.type === 'input_file') {
      if (!historyMedia(part, mask, kind === 'function_call_output'))
        throw new TypeError('Unexpected history media source');
    } else if (['image_url','file_data','file_url','file_id'].some(k => Object.hasOwn(part, k))) {
      throw new TypeError('Unexpected history media type');
    }
  }
  let profile = kind;
  if (message) {
    if (generated && (submitted || row.role !== 'assistant'))
      throw new TypeError('Unexpected generated history parts');
    if (conversation) profile = 'conversation';
    else if (Object.hasOwn(row,'agent')) profile = 'agent';
    else profile = row.role === 'assistant' && !submitted ? 'generated' : 'submitted';
  }
  if (!contentMatches(parts,contentShapes[profile],rounded))
    throw new TypeError('Unexpected history content fields');
  for (const part of parts) {
    if (part.type !== 'output_text' || !part.annotations?.length) continue;
    // The native offsets count Unicode code points within one text part.
    let size = 0;
    for (const _ of part.text) ++size;
    for (const ref of part.annotations) {
      const valid = Object.hasOwn(ref,'index') ? ref.index >= 0 && ref.index <= size :
        ref.start_index >= 0 && ref.start_index < ref.end_index && ref.end_index <= size;
      if (!valid) throw new TypeError('Unexpected history citation position');
    }
  }
}

// Only follow schema locations. Application data and annotations can have
// the same key names without affecting a function's validation contract.
const numericConstraints = new Set(['minimum', 'maximum', 'exclusiveMinimum', 'exclusiveMaximum',
  'multipleOf', 'minItems', 'maxItems', 'minLength', 'maxLength', 'const', 'enum']);

// An older declaration may reference a constraint outside $defs. Follow
// only local pointers, with the same decoding as the streaming reader.
function historySchemaRef(root, ref) {
  if (typeof ref !== 'string' || !ref.startsWith('#')) return;
  let path;
  try { path = decodeURIComponent(ref.slice(1)); } catch { return; }
  if (!path) return root;
  if (!path.startsWith('/') || /~(?![01])/.test(path)) return;
  let node = root;
  for (const token of path.slice(1).split('/')) {
    const name = token.replaceAll('~1', '/').replaceAll('~0', '~');
    if (Array.isArray(node)) {
      if (!/^(?:0|[1-9][0-9]{0,19})$/.test(name) || Number(name) >= node.length) return;
    } else if (!record(node) || !Object.hasOwn(node, name)) return;
    node = node[name];
  }
  return node;
}

function checkHistorySchemaNumbers(root, lossy) {
  if (!lossy.has(root)) return;
  const pending = [root], seen = new Set();
  while (pending.length) {
    const node = pending.pop();
    if (!record(node) || seen.has(node)) continue;
    seen.add(node);
    for (const key of lossy.get(node)?.keys() ?? []) {
      if (numericConstraints.has(key)) throw new TypeError('Inexact function history constraint');
    }
    if (node.$ref) pending.push(historySchemaRef(root, node.$ref));
    pending.push(node.items, node.additionalProperties);
    for (const key of ['properties', '$defs', 'anyOf', 'oneOf', 'allOf']) {
      const children = node[key];
      if (record(children) || Array.isArray(children))
        for (const child of Object.values(children)) pending.push(child);
    }
  }
}

function retainSearchNumbers(group, lossy, retained) {
  const invalid = () => { throw new TypeError('Inexact file search history constraint'); };
  function retain(owner, key) {
    const token = lossy.get(owner)?.get(key);
    if (!retained || typeof JSON.rawJSON !== 'function' || typeof token !== 'string' ||
        token.length > 16384 || !Number.isFinite(owner[key])) invalid();
    retained.push([owner, key, JSON.rawJSON(token)]);
  }
  if (lossy.get(group)?.has('max_num_results')) invalid();
  if (lossy.get(group.ranking_options)?.has('score_threshold'))
    retain(group.ranking_options, 'score_threshold');
  const pending = [group.filters];
  while (pending.length) {
    const node = pending.pop();
    for (const key of lossy.get(node)?.keys() ?? []) {
      if (key === 'filters' && Array.isArray(node.filters)) {
        for (const child of node.filters) if (lossy.has(child)) pending.push(child);
      } else if (key === 'value' && Array.isArray(node.value)) {
        for (const index of lossy.get(node.value).keys()) retain(node.value, index);
      } else if (key === 'value') retain(node, key);
      else invalid();
    }
  }
}

function checkHistoryToolNumbers(tools, lossy, retained) {
  if (!Array.isArray(tools) || !lossy.has(tools)) return;
  for (const group of tools) {
    if (group?.type === 'file_search') retainSearchNumbers(group, lossy, retained);
    const children = group?.type === 'namespace' && Array.isArray(group.tools) ? group.tools : [group];
    for (const tool of children) {
      if (tool?.type !== 'function') continue;
      checkHistorySchemaNumbers(tool.parameters, lossy);
      checkHistorySchemaNumbers(tool.output_schema, lossy);
    }
  }
}

async function historyGet(client, path, query, include, signal, multiAgent, exactFileSearch) {
  if (include.length) query.include = [...include];
  const selected = new Set(query.include);
  const headers = multiAgent ? {'OpenAI-Beta':'responses_multi_agent=v1'} : {};
  const scoped = singleRequestClient(client);
  if (path.startsWith('/responses/')) checkResponseHeaders(scoped);
  const wire = await scoped.get(path, {
    query, headers, signal, maxRetries:0, fetchOptions:{redirect:'error'},
  }).asResponse();
  const Invalid = path.startsWith('/responses/') ? InputPageError : TypeError;
  const bytes = await checkedResponseBytes(wire,'application/json',undefined,false,Invalid);
  return checkedHistory(path, () => decodeHistory(bytes,selected,exactFileSearch));
}

function checkedHistory(path, validate) {
  try {
    return validate();
  } catch (error) {
    if (!path.startsWith('/responses/') || !(error instanceof TypeError)) throw error;
    throw new InputPageError(error.message,{cause:error});
  }
}

function decodeHistory(bytes, selected, exactFileSearch) {
  // Item bodies can include arbitrary tool data. Do not apply the receipt
  // timestamp policy to an unrelated field with the same name.
  const rounded = new WeakMap(), lossy = new WeakMap();
  const text = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(bytes);
  const body = decodeResponseObject(text, new Set(), null, rounded, lossy);
  const items = body.object === 'list' && Array.isArray(body.data) ? body.data : [body];
  const retained = exactFileSearch ? [] : null;
  for (const item of items) {
    if (item?.type === 'additional_tools' || item?.type === 'tool_search_output')
      checkHistoryToolNumbers(item.tools, lossy, retained);
    if (item?.type === 'mcp_call' && lossy.has(item.error))
      throw new TypeError('Inexact MCP history error');
    if (item?.type === 'mcp_list_tools' && lossy.has(item.tools))
      throw new TypeError('Inexact MCP history directory');
  }
  // First verify the typed page, then substitute only original number
  // tokens. Never change the SDK request or the shape used for validation.
  return [body, selected, rounded, () => {
    for (const [owner, key, token] of retained ?? []) owner[key] = token;
  }];
}

// Internal discriminator for follow-up reads. A fetch or a failed body
// read may also throw TypeError. Do not classify either as a bad page.
export class InputPageError extends TypeError {}

async function historyPage(client, path, processed,
                           {order, limit, include, beta, multiAgent, exactFileSearch, signal, expectedAfter = null}) {
  if (!['asc', 'desc'].includes(order) || !count(limit, 100) || !limit ||
      typeof beta !== 'boolean' || typeof multiAgent !== 'boolean' || typeof exactFileSearch !== 'boolean' ||
      !Array.isArray(include) || ![...include].every(k => text(k, 128) && k))
    throw new TypeError('Invalid history page options');
  const length = Array.isArray(processed) ? processed.length : null;
  if (!count(length,4096)) throw new TypeError('Invalid history progress');
  const seen = new Set();
  let after = null;
  // Read each entry once. An empty array has no cursor, even if it owns a "-1" key.
  for (let i = 0; i < length; ++i) {
    if (!Object.hasOwn(processed,i)) throw new TypeError('Invalid history progress');
    const id = processed[i];
    if (!inputId(id)) throw new TypeError('Invalid history progress');
    if (seen.has(id)) throw new TypeError('Repeated history progress');
    seen.add(id);
    after = id;
  }
  if (expectedAfter !== null && expectedAfter !== after)
    throw new TypeError('Conflicting response input progress');
  const query = {limit, order};
  if (beta) query.beta = 'true';
  if (after !== null) query.after = after;
  const [page, selected, rounded, finish] = await historyGet(client, path, query, include, signal,
    multiAgent, exactFileSearch);
  return checkedHistory(path, () => checkedHistoryPage(page,selected,rounded,finish,path,multiAgent,limit,seen));
}

function checkedHistoryPage(page, selected, rounded, finish, path, multiAgent, limit, seen) {
  const {data:rows, has_more:more} = page;
  if (Object.keys(page).length !== 5 ||
      !['object','data','first_id','last_id','has_more'].every(k => Object.hasOwn(page,k)) ||
      page.object !== 'list' || !Array.isArray(rows) || rows.length > limit ||
      typeof more !== 'boolean' || (more && !rows.length)) {
    throw new TypeError('Unexpected history page');
  }
  const profiles = path.startsWith('/responses/') ? (multiAgent ? agentFields : inputFields) : itemFields;
  for (const row of rows) {
    if (!record(row) || !inputId(row.id) || seen.has(row.id)) throw new TypeError('Unexpected history item');
    checkHistoryItem(row, selected, profiles, rounded);
    seen.add(row.id);
  }
  if (page.first_id !== (rows[0]?.id ?? '') || page.last_id !== (rows.at(-1)?.id ?? ''))
    throw new TypeError('Unexpected history cursor');
  if (seen.size > 4096 || (more && seen.size === 4096))
    throw new TypeError('History changed beyond the conversation item limit');
  finish();
  return page;
}
