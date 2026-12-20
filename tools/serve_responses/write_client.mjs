// The embedded selector is part of the named beta resource path.
function betaWrite(method, path, query) {
  if (query != null && (typeof query !== 'object' || Object.keys(query).length)) return false;
  return method === 'DELETE' ? /^\/responses\/resp_[A-Za-z0-9_-]{1,123}\?beta=true$/.test(path) :
    method === 'POST' && /^\/responses(?:\/compact|\/input_tokens|\/resp_[A-Za-z0-9_-]{1,123}\/cancel)?\?beta=true$/.test(path);
}

function noAuthReplay(client, opts) {
  if (client._workloadIdentityAuth == null) return opts;
  return {...opts, __metadata:{...opts.__metadata, workloadIdentityTokenRefreshed:true}};
}

function singleRequestClient(client) {
  const scoped = client.withOptions({maxRetries: 0});
  if (scoped === client || typeof scoped.request !== 'function' ||
      typeof scoped.buildURL !== 'function') {
    throw new TypeError('Expected a private SDK request client');
  }
  if (/[?#]/.test(scoped.baseURL) || /[?#]/.test(scoped.buildURL('/', {}))) {
    throw new TypeError('Unexpected SDK query');
  }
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
      checkFetchOptions(opts.fetchOptions);
      return {...opts, maxRetries: 0, fetchOptions: {...opts.fetchOptions, redirect: 'error'}};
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
  return {...body, q4t_replay_only: true};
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
const uploadIntegerFields = new Set(['bytes', 'created_at', 'expires_at']);
const uploadFields = ['id', 'object', 'bytes', 'filename', 'purpose', 'created_at', 'status'];
const uploadText = (v, limit) => text(v, limit) && v.length > 0 &&
  !v.includes('\0') && new TextEncoder().encode(v).length <= limit;

function uploadLookup(request, key, uploadId, capabilities) {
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
  if (typeof key !== 'string' || !/^[!-+\--~]{1,255}$/.test(key) || !record(request) ||
      (uploadId !== null && (typeof uploadId !== 'string' || !/^upload_[0-9a-f]{32}$/.test(uploadId)))) {
    throw new TypeError('Invalid Upload lookup');
  }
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
  return {...body, q4t_replay_only: true};
}

function uploadReceipt(value, body, uploadId) {
  const invalid = new TypeError('Unexpected Upload receipt');
  const matches = (row, kind, id, ...extra) => record(row) && row.object === kind &&
    Object.keys(row).every(k => uploadFields.includes(k) || extra.includes(k)) &&
    typeof row.id === 'string' && id.test(row.id) && count(row.created_at) && row.created_at > 0 &&
    ['bytes', 'filename', 'purpose'].every(k => row[k] === body[k]);
  if (!matches(value, 'upload', /^upload_[0-9a-f]{32}$/, 'expires_at', 'file') ||
      (uploadId !== null && value.id !== uploadId) ||
      !count(value.expires_at) || value.expires_at !== value.created_at + 3600) throw invalid;
  if (value.status !== 'completed') {
    if (!['pending','cancelled','expired'].includes(value.status) || Object.hasOwn(value, 'file')) throw invalid;
    return value;
  }
  const file = value.file;
  if (!matches(file, 'file', /^file_[0-9a-f]{32}$/, 'expires_at') ||
      file.status !== 'processed' || file.created_at < value.created_at) throw invalid;
  // The file clock starts at assembly, independently of the upload deadline.
  const ttl = body.expires_after?.seconds ?? (body.purpose === 'batch' ? 2592000 : 0);
  if (ttl) {
    if (!count(file.expires_at) || file.expires_at !== file.created_at + ttl) throw invalid;
  } else if (Object.hasOwn(file, 'expires_at')) throw invalid;
  return value;
}

/** Pass null only when the original create reply and upload ID were lost. */
export async function recoverUploadWrite(client, request, {key, uploadId, capabilities, signal} = {}) {
  const body = uploadLookup(request, key, uploadId, capabilities);
  const wire = await singleWriteClient(client).post('/uploads', {
    headers: {'Idempotency-Key': key}, body, signal,
  }).asResponse();
  return uploadReceipt(await parseObject(wire, uploadIntegerFields), body, uploadId);
}

// Verify the original spelling before accepting a rounded day, timestamp,
// line number, request or token count as an integer.
const integerFields = new Set([
  'days', 'created_at', 'last_active_at', 'expires_at', 'in_progress_at', 'finalizing_at',
  'cancelling_at', 'completed_at', 'cancelled_at', 'failed_at', 'expired_at', 'line',
  'total', 'completed', 'failed', 'input_tokens', 'output_tokens', 'total_tokens',
  'cached_tokens', 'reasoning_tokens',
]);

function exactInteger(token) {
  if (typeof token !== 'string') return false;
  const [mantissa, exponent = '0'] = token.toLowerCase().replace(/^-/, '').split('e');
  const digits = mantissa.replace('.', '');
  const shift = Number(exponent) - (mantissa.split('.')[1] ?? '').length;
  return shift >= 0 || /^0+$/.test(digits) ||
    (digits.length + shift > 0 && /^0+$/.test(digits.slice(digits.length + shift)));
}

/** Count initial input once, before SDK decoding can discard duplicate or rounded fields. */
export async function countResponseInputTokens(client, request, {beta = false, signal} = {}) {
  if (!record(request) || typeof beta !== 'boolean') {
    throw new TypeError('Expected an input token request and boolean beta selector');
  }
  const path = '/responses/input_tokens' + (beta ? '?beta=true' : '');
  const wire = await singleWriteClient(client).post(path, {body:request, signal}).asResponse();
  const value = await parseObject(wire);
  if (Object.keys(value).length !== 2 || !Object.hasOwn(value, 'object') || value.object !== 'response.input_tokens' ||
      !Object.hasOwn(value, 'input_tokens') || !count(value.input_tokens)) {
    throw new TypeError('Unexpected Responses input token count');
  }
  return value.input_tokens;
}

async function readObject(client, path, headers, signal) {
  const wire = await singleRequestClient(client).get(path, {
    headers, signal, maxRetries: 0, fetchOptions: {redirect: 'error'},
  }).asResponse();
  return parseObject(wire);
}

async function parseObject(wire, exactFields = integerFields) {
  const h = wire.headers, media = h.get('content-type') ?? '';
  const length = h.get('content-length'), transfer = h.get('transfer-encoding');
  const coding = (h.get('content-encoding') ?? 'identity').toLowerCase().split(',').map(s => s.trim());
  if (wire.status !== 200 || h.has('content-range') || media.includes(',') ||
      media.split(';')[0].trim().toLowerCase() !== 'application/json' ||
      (transfer !== null && (length !== null || transfer.trim().toLowerCase() !== 'chunked')) ||
      coding.some(v => !['gzip','x-gzip','br','deflate','zstd','identity'].includes(v)) ||
      (length !== null && (!/^[0-9]+$/.test(length) || !/[1-9]/.test(length)))) {
    await wire.body?.cancel().catch(() => {});
    throw new TypeError('Unexpected status response');
  }
  const bytes = await wire.arrayBuffer();
  if (length !== null && coding.every(v => v === 'identity') &&
      length.replace(/^0+/, '') !== String(bytes.byteLength)) throw new TypeError('Unexpected status response length');
  const text = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(bytes);
  // As in files_client, compare the number of names after decoding to the
  // number of unquoted colons. This catches escaped and nested duplicates.
  let fields = 0, quoted = false, data;
  try {
    data = JSON.parse(text, (key, value, context) => {
      if (value !== null && typeof value === 'object' && !Array.isArray(value))
        fields += Object.keys(value).length;
      if (Number.isSafeInteger(value) && exactFields.has(key) &&
          !exactInteger(context?.source)) return NaN;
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

/** Read current grant state once. It cannot identify a particular cancellation. */
export async function readChatKitSessionStatus(client, sessionId, {expiresAt, capabilities, signal} = {}) {
  const service = capabilities?.chatkit, info = service?.session_status;
  if (service?.selector !== 'chatkit_beta=v1' || info?.method !== 'GET' || info.client_secret !== false ||
      info.path !== '/v1/chatkit/sessions/{session_id}/status' || info.retention_after_expiry_seconds !== 86400) {
    throw new TypeError('ChatKit session status is unavailable');
  }
  if (typeof sessionId !== 'string' || !/^cksess_[A-Za-z0-9_-]{1,121}$/.test(sessionId) ||
      !Number.isSafeInteger(expiresAt) || expiresAt < 1) {
    throw new TypeError('Expected the original ChatKit session ID and expiry');
  }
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

/** Read current state once. Errors including a 404 leave the outcome unknown. */
export async function readCancellationStatus(client, target, {signal} = {}) {
  for (const [pattern, kinds, parent, cancelled, pending, other] of cancellationTargets) {
    const match = typeof target === 'string' && pattern.exec(target);
    if (!match) continue;
    const path = target.slice(3, -'/cancel'.length);
    const headers = ['thread_id','vector_store_id'].includes(parent) ? {'OpenAI-Beta': 'assistants=v2'} : {};
    const data = await readObject(client, path, headers, signal);
    if (!kinds.includes(data?.object) || data.id !== match.at(-1) || (parent && data[parent] !== match[1])) {
      throw new TypeError('Unexpected cancellation lookup resource');
    }
    const {id, object, status} = data;
    const state = status === cancelled ? 'cancelled' : pending.includes(status) ? 'pending' :
      other.includes(status) ? 'other_terminal' : null;
    if (!state) throw new TypeError('Unexpected cancellation lookup status');
    return {id, object, status, state};
  }
  throw new TypeError('Expected the original /v1 cancellation target');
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
  const seen = new Set();
  let previous;
  for (let i = 0; i < maxPages; ++i) {
    const query = {limit:100, order:'desc'};
    if (previous) query.after = previous.id;
    const wire = await singleRequestClient(client).get('/containers', {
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

/** Read one native input page. Commit last_id only after processing the page. */
export async function readResponseInputPage(client, responseId, options = {}) {
  const {after = null, order = 'desc', limit = 20, include = [], beta = false,
    multiAgent = false, signal, ...extra} = options;
  if (Object.keys(extra).length || !inputId(responseId) || !/^resp_.+/.test(responseId))
    throw new TypeError('Invalid response input page options');
  return historyPage(client, '/responses/'+responseId+'/input_items', after === null ? [] : [after],
    {order, limit, include, beta, multiAgent, signal});
}

/** Supply all processed IDs in reading order. Do not advance on failure. */
export async function readConversationItemPage(client, conversationId, options = {}) {
  const {processedIds = [], order = 'desc', limit = 20, include = [], signal, ...extra} = options;
  if (Object.keys(extra).length || !inputId(conversationId) || !/^conv_.+/.test(conversationId))
    throw new TypeError('Invalid conversation page options');
  return historyPage(client, '/conversations/'+conversationId+'/items', processedIds,
    {order, limit, include, beta:false, multiAgent:false, signal});
}

async function historyPage(client, path, processed, {order, limit, include, beta, multiAgent, signal}) {
  if (!['asc', 'desc'].includes(order) || !count(limit, 100) || !limit ||
      typeof beta !== 'boolean' || typeof multiAgent !== 'boolean' ||
      !Array.isArray(include) || ![...include].every(k => text(k, 128) && k))
    throw new TypeError('Invalid history page options');
  if (!Array.isArray(processed) || processed.length > 4096 || ![...processed].every(inputId))
    throw new TypeError('Invalid history progress');
  const seen = new Set(processed);
  if (seen.size !== processed.length) throw new TypeError('Repeated history progress');
  const after = processed.length ? processed[processed.length - 1] : null;
  const query = {limit, order};
  if (beta) query.beta = 'true';
  if (after !== null) query.after = after;
  if (include.length) query.include = [...include];
  const headers = multiAgent ? {'OpenAI-Beta':'responses_multi_agent=v1'} : {};
  const wire = await singleRequestClient(client).get(path, {
    query, headers, signal, maxRetries:0, fetchOptions:{redirect:'error'},
  }).asResponse();
  // Item bodies can include arbitrary tool data. Do not apply the receipt
  // timestamp policy to an unrelated field with the same name.
  const page = await parseObject(wire, new Set());
  const {data:rows, has_more:more} = page;
  if (page.object !== 'list' || !Array.isArray(rows) || rows.length > limit ||
      typeof more !== 'boolean' || (more && !rows.length)) {
    throw new TypeError('Unexpected history page');
  }
  for (const row of rows) {
    if (!record(row) || !inputId(row.id) || seen.has(row.id) ||
        !text(row.type, 128) || !row.type) throw new TypeError('Unexpected history item');
    seen.add(row.id);
  }
  if (page.first_id !== (rows[0]?.id ?? '') || page.last_id !== (rows.at(-1)?.id ?? ''))
    throw new TypeError('Unexpected history cursor');
  if (seen.size > 4096 || (more && seen.size === 4096))
    throw new TypeError('History changed beyond the conversation item limit');
  return page;
}
