// Consume raw pages so the SDK cannot infer a continuation from the last row.
import {setTimeout as sleep} from 'node:timers/promises';
import {completeBodyLength} from '../examples/js/node_transport.mjs';
import {pinOperationDefaults} from './write_client.mjs';

const identity = value => typeof value === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(value);

// JSON.parse can round a fraction to a safe integer or underflow to zero.
// Verify the decimal scale of the original token before using a sort key.
function integralToken(token) {
  if (typeof token !== 'string' || token.length > 16384) return false;
  const [number, exponent = '0'] = token.toLowerCase().replace(/^-/, '').split('e');
  const [whole, fraction = ''] = number.split('.');
  const shift = Number(exponent) - fraction.length;
  const digits = whole + fraction;
  return shift >= 0 || /^0+$/.test(digits) ||
    (digits.length + shift > 0 && /^0+$/.test(digits.slice(digits.length + shift)));
}

function decodePage(source, checkTime = false) {
  // JSON.parse validates syntax but collapses repeated object members.
  // In valid JSON each unquoted colon denotes one member. Comparing the
  // counts also catches equivalent escaped names and nested duplicates.
  let members = 0;
  const page = JSON.parse(source, (key, value, context) => {
    if (checkTime && key === 'created_at' && Number.isSafeInteger(value) &&
        !integralToken(context?.source)) throw new TypeError('Inexact Files timestamp');
    if (value !== null && typeof value === 'object' && !Array.isArray(value))
      members += Object.keys(value).length;
    return value;
  });
  let quoted = false;
  for (let i = 0; i < source.length; ++i) {
    if (quoted && source[i] === '\\') ++i;
    else if (source[i] === '"') quoted = !quoted;
    else if (!quoted && source[i] === ':') --members;
  }
  if (members !== 0) throw new TypeError('Duplicate Files JSON key');
  return page;
}

function completeJson(headers) {
  const media = headers.get('content-type');
  return !headers.has('content-range') && !!media && !media.includes(',') &&
    media.split(';')[0].trim().toLowerCase() === 'application/json';
}

function retryDelay(headers) {
  if (!completeJson(headers) || (headers.get('x-should-retry') ?? 'true').trim().toLowerCase() !== 'true')
    return;
  const seconds = headers.get('retry-after'), millis = headers.get('retry-after-ms');
  if (seconds === null && millis === null) return 0;
  if (seconds !== null && millis !== null) return;
  const hint = (seconds ?? millis).trim();
  if (!/^[0-9]{1,4}$/.test(hint)) return;
  const ms = Number(hint) * (seconds === null ? 1 : 1000);
  if (ms <= 1000) return ms;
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

// The SDK parses errors before asResponse() returns, losing duplicate keys.
// Observe only 503s on a private reader. Pass the bytes on to the SDK so
// callers still get the original typed error and headers on refusal.
function fileReader(client) {
  const reader = client.withOptions(requestCopyOptions(client));
  pinOperationDefaults(client, reader);
  // A default purpose or cursor can silently truncate a traversal. Fetch
  // options are applied after the SDK selects the method and headers.
  if (/[?#]/.test(reader.baseURL ?? '') ||
      (typeof reader.buildURL === 'function' && /[?#]/.test(reader.buildURL('/files', {}))) ||
      ['method', 'headers', 'body', 'signal'].some(key => Object.hasOwn(reader.fetchOptions ?? {}, key))) {
    throw new TypeError('Unexpected SDK override on Files list');
  }
  // Preserve the caller's explicit filters for this entire traversal.
  if (reader !== client && reader._options?.defaultQuery) {
    reader._options = {...reader._options, defaultQuery:{}};
  }
  if (reader !== client) reader.fetchOptions = {...reader.fetchOptions};
  const state = {reader};
  if (reader === client || typeof reader.fetchWithTimeout !== 'function') return state;
  const fetch = reader.fetchWithTimeout.bind(reader);
  reader.fetchWithTimeout = async (...args) => {
    state.delay = undefined;
    const response = await fetch(...args);
    if (response.status !== 503 || !response.body) return response;
    const delay = retryDelay(response.headers);
    if (delay === undefined) return response;
    const bytes = new Uint8Array(65536);
    let size = 0;
    const body = response.body.pipeThrough(new TransformStream({
      transform(chunk, stream) {
        if (size + chunk.byteLength < bytes.length) bytes.set(chunk, size);
        size += chunk.byteLength;
        stream.enqueue(chunk);
      },
      flush() {
        if (size >= bytes.length || !completeBodyLength(response.headers, size)) return;
        try {
          const decoder = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true});
          const error = decodePage(decoder.decode(bytes.subarray(0, size)))?.error;
          if (error?.code === 'file_list_memory_exhausted') state.delay = delay;
        } catch {
          // A malformed error never authorizes another GET.
        }
      },
    }));
    return new Response(body, {status:503, statusText:response.statusText, headers:response.headers});
  };
  return state;
}

async function readPage(response, limit) {
  if (response.status !== 200 || !completeJson(response.headers)) {
    await response.body?.cancel();
    throw new TypeError('Expected a complete Files JSON page');
  }
  // Allow for six-byte escapes in a native filename of up to 1024 bytes.
  const maximum = 65536 + 8192 * limit;
  let remaining = maximum;
  const decoder = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true});
  let source = '';
  for await (const chunk of response.body) {
    if (chunk.byteLength > remaining) throw new TypeError('Files page exceeds byte limit');
    remaining -= chunk.byteLength;
    source += decoder.decode(chunk, {stream: true});
  }
  if (!completeBodyLength(response.headers, maximum - remaining))
    throw new TypeError('Inconsistent Files response length');
  return decodePage(source + decoder.decode(), true);
}

function check(page, query, seen, previous) {
  if (page?.object !== 'list' || typeof page.has_more !== 'boolean' ||
      !Array.isArray(page.data) || page.data.length > query.limit)
    throw new TypeError('Invalid Files page');
  const rows = page.data;
  for (const row of rows) {
    if (row?.object !== 'file' || !identity(row.id) || seen.has(row.id) ||
        !Number.isSafeInteger(row.created_at) || row.created_at < 0 ||
        typeof row.purpose !== 'string' ||
        (query.purpose !== undefined && row.purpose !== query.purpose))
      throw new TypeError('Invalid, repeated or unrequested file');
    if (previous) {
      const increasing = row.created_at === previous.time ?
        row.id > previous.id : row.created_at > previous.time;
      if (increasing !== (query.order === 'asc')) throw new TypeError('Files page out of order');
    }
    previous = {time: row.created_at, id: row.id};
    seen.add(row.id);
  }
  if (page.first_id !== (rows[0]?.id ?? '') || page.last_id !== (rows.at(-1)?.id ?? '') ||
      (!rows.length && page.has_more)) throw new TypeError('Invalid Files page cursors');
  return previous;
}

/** Yield q4t Files pages without retrying the same over-budget request. */
export async function* iterFilePages(client, options = {}) {
  const {limit = 10000, order = 'desc', purpose, after, signal} = options;
  if (!Number.isInteger(limit) || limit < 1 || limit > 10000 ||
      !['asc', 'desc'].includes(order) || (after !== undefined && !identity(after)) ||
      (purpose !== undefined && typeof purpose !== 'string'))
    throw new TypeError('Invalid Files page options');
  const query = {limit, order};
  if (purpose !== undefined) query.purpose = purpose;
  if (after !== undefined) query.after = after;
  const seen = new Set(after === undefined ? [] : [after]);
  const state = fileReader(client);
  let previous;
  for (;;) {
    signal?.throwIfAborted();
    let response;
    state.delay = undefined;
    try {
      const request = {maxRetries: 0, signal, fetchOptions: {redirect: 'error'}};
      // Workload identity has a separate 401 replay budget in both SDKs.
      // Consume it for each GET, including a reduced or resumed page.
      if (state.reader._workloadIdentityAuth != null)
        request.__metadata = {workloadIdentityTokenRefreshed: true};
      response = await state.reader.files.list({...query}, request).asResponse();
    } catch (error) {
      if (error?.status !== 503 || error.code !== 'file_list_memory_exhausted' ||
          state.delay === undefined || query.limit === 1) throw error;
      // Timers may fire just short of the requested interval.
      const until = performance.now() + state.delay;
      for (let ms = state.delay; ms > 0; ms = until - performance.now())
        await sleep(Math.ceil(ms), undefined, {signal});
      // At most five reductions per traversal, including from 10,000.
      query.limit = Math.min(16, Math.floor(query.limit / 2));
      continue;
    }
    const page = await readPage(response, query.limit);
    previous = check(page, query, seen, previous);
    const more = page.has_more;
    if (more) query.after = page.last_id;
    yield page;
    if (!more) return;
  }
}
