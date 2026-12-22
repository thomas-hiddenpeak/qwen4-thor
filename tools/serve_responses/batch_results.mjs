/** Index downloaded q4t Batch JSONL only after both result files pass. */
import { createHash } from 'node:crypto';
import { parseCompletion, parseJson, validateOutputReceipts, validateToolSelection } from '../examples/js/chat_client.mjs';
import { readResponseResource } from './stream_client.mjs';
import {
  batchFileBytes, fileOperationClient, parseResponseObject, readBatchSnapshot,
  readVerifiedFile, receiveBatchOutput, validateBatchReceipt,
} from './write_client.mjs';

const inputLimit = 200_000_000;
const inputLine = 96 << 20;
const resultLine = (192 << 20) + 65536;
const record = v => v !== null && typeof v === 'object' && !Array.isArray(v);
const text = v => typeof v === 'string' && v.length > 0 && !/[\uD800-\uDFFF]/u.test(v);
const hasKeys = (obj, keys) => record(obj) && Object.keys(obj).length === keys.length &&
  keys.every(key => Object.hasOwn(obj, key));
const integers = new Set(['status_code','completed_at']);

function check(ok, reason) {
  if (!ok) throw new TypeError('Batch results: ' + reason);
}

function parse(raw) {
  const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true });
  return parseResponseObject(decoder.decode(raw), integers);
}

// Grow only the current line. Chunks may be recycled as soon as the iterator advances.
async function* lines(source, size, expected) {
  const limit = size ?? inputLimit, lineLimit = size == null ? inputLine : resultLine;
  check(expected == null || typeof expected === 'string' && /^[0-9a-f]{64}$/.test(expected), 'invalid SHA-256');
  const digest = expected == null ? null : createHash('sha256');
  let line = Buffer.alloc(0), total = 0, used = 0;
  for await (const chunk of source instanceof Uint8Array ? [source] : source) {
    check(chunk instanceof Uint8Array, 'expected byte chunks');
    total += chunk.byteLength;
    check(total <= limit, 'file too long');
    let start = 0;
    while (start < chunk.byteLength) {
      const nl = chunk.indexOf(10, start), end = nl < 0 ? chunk.byteLength : nl + 1;
      const needed = used + end - start;
      check(needed <= lineLimit + Number(nl >= 0 && size == null), 'line too long');
      if (needed > line.length) {
        const next = Buffer.allocUnsafe(Math.min(lineLimit + 1, Math.max(4096, line.length * 2, needed)));
        line.copy(next, 0, 0, used);
        line = next;
      }
      line.set(chunk.subarray(start, end), used);
      used = needed;
      start = end;
      if (nl >= 0) {
        digest?.update(line.subarray(0, used));
        yield line.subarray(0, used);
        used = 0;
      }
    }
  }
  if (size == null) {
    if (used) {
      digest?.update(line.subarray(0, used));
      yield line.subarray(0, used);
    }
  } else {
    check(total === size && !used, 'incomplete result file');
  }
  check(!digest || digest.digest('hex') === expected, 'file digest mismatch');
}

function modelName(value) {
  return text(value) && Buffer.byteLength(value) <= 256 && !/[\x00-\x20\x7f]/.test(value);
}

async function original(source, endpoint, model, count, expected, bindInputs) {
  check(modelName(model), 'invalid batch model');
  const positions = new Map();
  let offset = 0;
  for await (const raw of lines(source, undefined, expected)) {
    check(positions.size < count, 'extra input row');
    const row = parse(raw), { custom_id: key, body } = row;
    check(hasKeys(row, ['custom_id','method','url','body']) && text(key) && !positions.has(key) &&
      row.method === 'POST' && row.url === endpoint && record(body) &&
      (body.stream == null || body.stream === false), 'invalid input row');
    if (['/v1/completions','/v1/embeddings'].includes(endpoint)) {
      check(Object.hasOwn(body, 'model'), 'missing input model');
    }
    const requested = Object.hasOwn(body, 'model') ? body.model : model;
    check(modelName(requested), 'invalid input model');
    // The three generation endpoints echo the requested name, including aliases.
    const echo = ['/v1/chat/completions','/v1/completions','/v1/responses'].includes(endpoint);
    let external;
    if (['/v1/chat/completions','/v1/completions'].includes(endpoint) &&
        (Object.hasOwn(body, 'request_id') || Object.hasOwn(body, 'cancel_token'))) {
      external = body.request_id;
      check(text(external) && /^[A-Za-z0-9_-]{1,128}$/.test(external) &&
        !/^(chatcmpl|cmpl)-auto-/.test(external) && text(body.cancel_token) &&
        /^[0-9a-f]{64}$/.test(body.cancel_token), 'invalid row credentials');
    }
    const binding = bindInputs ? {endpoint, model: requested, input_offset: offset, input_bytes: raw.length,
      input_sha256: createHash('sha256').update(raw).digest('hex')} : undefined;
    positions.set(key, [positions.size, echo ? requested : model, external, binding]);
    offset += raw.length;
  }
  check(positions.size === count, 'missing input row');
  return positions;
}

function downloads(batch, files, ttl) {
  const pending = new Map(), plan = [];
  for (const [lane, suffix] of [['output','_output.jsonl'], ['error','_errors.jsonl']]) {
    const id = batch[lane + '_file_id'];
    if (id != null) pending.set(id, {lane, filename:batch.id + suffix});
  }
  for (const entry of files) {
    check(record(entry?.file) && Object.hasOwn(entry, 'chunks'), 'expected File and byte chunks');
    const {file, chunks} = entry;
    const {id} = file;
    check(text(id) && pending.has(id), 'unexpected result file');
    const {lane, filename} = pending.get(id);
    pending.delete(id);
    const bytes = batchFileBytes(file, id, filename, ttl);
    plan.push({lane, id, bytes, chunks, sha256:entry.sha256});
  }
  check(!pending.size, 'missing result file');
  return plan;
}

function outcome({response, error}, lane, endpoint, model, external, requests) {
  if (response === null) {
    check(lane === 'error' && hasKeys(error, ['code','message']) &&
      text(error.code) && text(error.message), 'invalid row error');
    return [null, null, null, error.code];
  }
  check(error === null && hasKeys(response, ['request_id','status_code','body']), 'invalid row response');
  const {request_id:id, status_code:status, body} = response;
  check(text(id) && /^req_tool_run_[0-9a-f]{32}$/.test(id) && !requests.has(id) &&
    Number.isSafeInteger(status) && record(body), 'invalid response identity');
  requests.add(id);
  if (lane === 'error') {
    const problem = body.error;
    check(status >= 400 && status <= 599 && record(problem) && text(problem.message) &&
      (problem.code == null || text(problem.code)), 'invalid HTTP error');
    return [id, status, null, problem.code ?? null];
  }
  check(status >= 200 && status < 300, 'error in output file');
  check(body.model === model, 'wrong response model');
  let state = null;
  if (endpoint === '/v1/responses') {
    state = body.status;
    check(body.object === 'response' && text(body.id) && /^resp_[0-9a-f]{32}$/.test(body.id) &&
      !requests.has(body.id) && Array.isArray(body.output) &&
      ['completed','failed','cancelled','incomplete'].includes(state), 'invalid Responses terminal');
    // Execution tickets and Response IDs have disjoint native prefixes.
    requests.add(body.id);
    check(state === 'completed' ? Number.isSafeInteger(body.completed_at) && body.completed_at > 0 :
      body.completed_at == null, 'inconsistent Responses completion time');
    const {error:problem, incomplete_details:details} = body;
    check(state === 'incomplete' ? record(details) && (details.reason == null ||
      ['max_output_tokens','content_filter'].includes(details.reason)) : details == null,
    'invalid incomplete response');
    if (state === 'failed') {
      check(record(problem) && text(problem.code) && typeof problem.message === 'string', 'invalid failed response');
      return [id, status, state, problem.code];
    }
    check(problem == null, 'unexpected response error');
  } else {
    check(body.error == null, 'unexpected response error');
    if (['/v1/chat/completions','/v1/completions'].includes(endpoint)) {
      const expected = endpoint === '/v1/chat/completions' ? 'chat.completion' : 'text_completion';
      check(body.object === expected && text(body.id) && (external === undefined || body.id === external) &&
        Array.isArray(body.choices) &&
        body.choices.length, 'invalid completion');
    } else if (endpoint === '/v1/embeddings') {
      check(body.object === 'list' && Array.isArray(body.data) && body.data.length, 'invalid embeddings');
    } else if (endpoint === '/v1/moderations') {
      check(Array.isArray(body.results) && body.results.length, 'invalid moderations');
    }
  }
  return [id, status, state, null];
}

/** Return byte references in original order. Check each digest (including LF) before use. */
export async function indexBatchResults(batch, {request, batchId, inputBytes, files, inputSha256, bindInputs = false}) {
  validateBatchReceipt(batch, request);
  const {status, endpoint, model} = batch;
  check(typeof bindInputs === 'boolean' && (!bindInputs || ['/v1/chat/completions','/v1/responses'].includes(endpoint)),
    'expected Chat or Responses input binding');
  const counts = {...batch.request_counts};
  check(batchId === batch.id && ['completed','cancelled','expired'].includes(status) && counts.total > 0,
    'expected a finalized batch with rows');
  // Snapshot all bindings before awaiting the first byte.
  const plan = downloads(batch, files, request.output_expires_after?.seconds ?? 2592000);
  const positions = await original(inputBytes, endpoint, model, counts.total, inputSha256, bindInputs);
  return indexRows(batchId, status, endpoint, counts, plan, positions);
}

async function indexRows(batchId, status, endpoint, counts, plan, positions) {
  const rows = Array(positions.size).fill(null), identifiers = new Set(), requests = new Set();
  for (const {lane, id:fileId, bytes, chunks, sha256} of plan) {
    let offset = 0, previous = -1, seen = 0;
    for await (const raw of lines(chunks, bytes, sha256)) {
      const row = parse(raw), {custom_id:key, id} = row;
      check(hasKeys(row, ['id','custom_id','response','error']) && text(key) && positions.has(key) &&
        text(id) && /^batch_req_tool_run_[0-9a-f]{32}$/.test(id) && !identifiers.has(id), 'invalid result row');
      identifiers.add(id);
      const [index, expectedModel, external, binding] = positions.get(key);
      check(index > previous && rows[index] === null, 'duplicate or out-of-order result');
      previous = index;
      const [request_id, status_code, response_status, error_code] =
        outcome(row, lane, endpoint, expectedModel, external, requests);
      rows[index] = {index, custom_id:key, id, batch_id:batchId, batch_status:status,
        file_id:fileId, lane, offset, bytes:raw.length, sha256:createHash('sha256').update(raw).digest('hex'),
        request_id, status_code, response_status, error_code, ...binding};
      offset += raw.length;
      seen++;
    }
    check(seen === counts[lane === 'output' ? 'completed' : 'failed'], 'result count mismatch');
  }
  check(rows.every(Boolean), 'missing result row');
  return rows;
}

/** Check one complete job and both downloads. 'from_origin' records digests only for future use. */
export async function readBatchResults(client, request, {
  batchId, inputBytes, inputSha256, fileDigests, maxBytes, signal,
}) {
  check(Number.isSafeInteger(maxBytes) && maxBytes > 0, 'invalid download budget');
  check(inputBytes instanceof Uint8Array && inputBytes.length && inputBytes.length <= inputLimit,
    'expected original input bytes');
  const source = Buffer.from(inputBytes);
  check(createHash('sha256').update(source).digest('hex') === inputSha256, 'original input digest mismatch');
  const first = fileDigests === 'from_origin';
  let pinned;
  if (!first) {
    check(record(fileDigests), 'expected saved File digests or explicit from_origin');
    pinned = new Map(Object.entries(fileDigests));
    check(pinned.size >= 1 && pinned.size <= 2, 'expected one or two digests');
    for (const [id, digest] of pinned) {
      check(/^file_[0-9a-f]{32}$/.test(id) && typeof digest === 'string' && /^[0-9a-f]{64}$/.test(digest),
        'invalid File digest');
    }
  }
  // Both the request and digest table must be independent of caller mutations during the GETs.
  const body = structuredClone(request);
  client = fileOperationClient(client);
  const {batch, files:metadata} = await readBatchSnapshot(client, body, {batchId, signal});
  const {endpoint, status, model, request_counts:counts} = batch;
  check(metadata.length && counts.total > 0, 'expected a finalized batch with rows and files');
  check(first || (pinned.size === metadata.length && metadata.every(f => pinned.has(f.id))),
    'incomplete File digest set');
  check(metadata.reduce((sum, f) => sum + f.bytes, 0) <= maxBytes, 'combined file budget exceeded');
  const bind = ['/v1/chat/completions', '/v1/responses'].includes(endpoint);
  const positions = await original(source, endpoint, model, counts.total, undefined, bind);
  const files = [];
  for (const file of metadata) {
    signal?.throwIfAborted();
    if (first) {
      files.push({file, ...await receiveBatchOutput(client, file, maxBytes, signal)});
    } else {
      const sha256 = pinned.get(file.id);
      const chunks = await readVerifiedFile(client, file.id, {
        expectedBytes:file.bytes, sha256, maxBytes, signal,
      });
      files.push({file, chunks, sha256});
    }
  }
  const plan = downloads(batch, files, body.output_expires_after?.seconds ?? 2592000);
  const rows = await indexRows(batchId, status, endpoint, counts, plan, positions);
  signal?.throwIfAborted();
  return {batch, files, rows, verification:first ? 'from_origin' : 'pinned'};
}

function boundLine(raw, size, digest, limit) {
  check(raw instanceof Uint8Array && raw.byteLength === size && size > 0 && size <= limit, 'line length mismatch');
  const data = Buffer.from(raw);
  check(createHash('sha256').update(data).digest('hex') === digest, 'line digest mismatch');
  const source = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true}).decode(data);
  // No global integer keys here. A name like completed_at may also occur
  // inside user data. Check every token, then check actual fields in outcome.
  return parseResponseObject(source, new Set(), (value, token) => {
    check(Number.isFinite(value) && (!Number.isInteger(value) || Number.isSafeInteger(value)) &&
      (token === String(value) || typeof parseJson(token, {exactNumbers: true}) === 'number'),
    'lossy generation number');
    return true;
  });
}

/** Read an indexed HTTP 200. A checked completion or resource can still be a refusal or non-answer. */
export function readBatchGeneration(ref, {inputLine: input, resultLine: output, toolHistory, mcpApprovalRequests}) {
  check(ref?.lane === 'output' && ref.status_code === 200 &&
    ['/v1/chat/completions','/v1/responses'].includes(ref.endpoint), 'expected a bound HTTP 200 generation');
  const src = boundLine(input, ref.input_bytes, ref.input_sha256, inputLine + 1);
  const row = boundLine(output, ref.bytes, ref.sha256, resultLine);
  check(src.url === ref.endpoint && src.method === 'POST' && src.custom_id === ref.custom_id &&
    row.custom_id === ref.custom_id && row.id === ref.id, 'row identity mismatch');
  const request = src.body;
  check(modelName(ref.model) && (!Object.hasOwn(request, 'model') || request.model === ref.model),
    'input model mismatch');
  const fields = ['request_id', 'status_code', 'response_status', 'error_code'];
  const actual = outcome(row, 'output', ref.endpoint, ref.model, request.request_id, new Set());
  check(actual.every((value, i) => value === ref[fields[i]]), 'indexed outcome mismatch');
  const body = row.response.body;
  if (ref.endpoint === '/v1/responses') {
    return readResponseResource(body, {request, toolHistory, mcpApprovalRequests});
  }
  check(toolHistory == null && mcpApprovalRequests == null, 'unexpected Responses history');
  check(Object.hasOwn(request, 'request_id') || /^chatcmpl-auto-[0-9a-f]{32}$/.test(body.id),
    'unexpected generated Chat ID');
  const result = parseCompletion(body);
  check((result.choices?.length ?? 1) === (request.n ?? 1), 'response choice count mismatch');
  validateOutputReceipts(request, result);
  validateToolSelection(request, result);
  return result;
}
