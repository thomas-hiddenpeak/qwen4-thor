// Aggregate q4t text completions only after the entire direct reply is checked.
import {isDeepStrictEqual} from 'node:util';
import {exactInteger, parseResponseObject, responseText, singleWriteClient}
  from '../serve_responses/write_client.mjs';

function check(ok, message) {
  if (!ok) throw new TypeError(message);
}

const count = n => Number.isSafeInteger(n) && n >= 0;
const text = s => typeof s === 'string' && !/[\uD800-\uDFFF]/u.test(s);
const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
const tokens = a => Array.isArray(a) && a.every(count);
const columns = ['tokens', 'token_logprobs', 'top_logprobs', 'text_offset'];

function plan(request) {
  check(object(request) && text(request.model) && request.model.length, 'missing completion model');
  const {prompt, stream_options: options} = request;
  let prompts = [prompt ?? ''];
  if (prompt != null && !text(prompt) && !tokens(prompt)) {
    check(Array.isArray(prompt) && (prompt.every(text) || prompt.every(tokens)), 'invalid prompt');
    prompts = prompt;
  }
  const size = prompts.length, limit = request.max_tokens ?? 16, echo = request.echo ?? false;
  const n = request.n ?? 1, candidates = request.best_of ?? n;
  const stream = request.stream ?? false, usage = options?.include_usage ?? false;
  const {request_id:id, cancel_token:cancel} = request;
  if (Object.hasOwn(request, 'request_id') || Object.hasOwn(request, 'cancel_token')) {
    check(text(id) && /^(?!(?:chat)?cmpl-auto-)[A-Za-z0-9_-]{1,128}$/.test(id) &&
      text(cancel) && /^[0-9a-f]{64}$/.test(cancel), 'invalid completion credentials');
  }
  check(count(n) && n > 0 && count(candidates) && candidates >= n && size * candidates <= 128 &&
    count(limit) && limit <= 2147483647 && typeof echo === 'boolean' &&
    (request.best_of == null || candidates <= 20) && (!stream || n === candidates) &&
    typeof stream === 'boolean' && (options == null || (stream && object(options))) &&
    (!options || !Object.hasOwn(options, 'include_usage') || typeof options.include_usage === 'boolean') &&
    (request.logprobs == null || (count(request.logprobs) && request.logprobs <= 5)),
    'invalid completion options');
  // Token arrays have a known cost without FIM. Empty prompts get one seed
  // token. The suffix and ordinary strings require the model tokenizer.
  const exact = request.suffix == null && prompts.every(Array.isArray);
  const minimum = prompts.reduce((sum, p) => {
    const length = Array.isArray(p) ? p.length : 0;
    return sum + (request.suffix == null ? Math.max(1, length) : 3 + length);
  }, 0);
  return {model:request.model, id, n, prompts, limit, echo, minimum, exact,
    maximum:size*candidates*limit, size:size*n, stream, usage, scores:request.logprobs != null};
}

function json(source) {
  // On this route all positive numbers and offsets are integers. Token
  // probabilities are nonpositive, and token strings can be arbitrary keys.
  return parseResponseObject(source, new Set(), (v, token) =>
    Number.isFinite(v) && (v < 0 || (count(v) && exactInteger(token))));
}

function* events(source) {
  let data = [], done = false;
  for (const line of source.replace(/\r\n?/g, '\n').split('\n').slice(0, -1)) {
    if (!line && !data.length) continue;
    check(!done, 'data after DONE');
    if (line.startsWith(':')) continue;
    if (line) {
      check(line.startsWith('data:'), 'invalid completion SSE field');
      data.push(line.slice(5).replace(/^ /, ''));
    } else {
      const value = data.join('\n');
      data = [];
      if (value === '[DONE]') done = true;
      else yield json(value);
    }
  }
  check(done && !data.length, 'missing DONE');
  check(/[\r\n]$/.test(source), 'data after DONE');
}

function usageOf(value, expected) {
  check(object(value) && count(value.prompt_tokens) && value.prompt_tokens >= expected.minimum &&
    (!expected.exact || value.prompt_tokens === expected.minimum) &&
    count(value.completion_tokens) && value.completion_tokens <= expected.maximum && count(value.total_tokens) &&
    value.total_tokens === value.prompt_tokens + value.completion_tokens, 'invalid completion usage');
  const {prompt_tokens, completion_tokens, total_tokens} = value;
  return {prompt_tokens, completion_tokens, total_tokens};
}

function appendScores(target, scores) {
  const valid = n => Number.isFinite(n) && n <= 0;
  check(object(scores) && columns.every(k => Array.isArray(scores[k]) &&
    scores[k].length === scores.tokens.length), 'logprob lengths');
  target.logprobs ??= Object.fromEntries(columns.map(k => [k, []]));
  for (const [i, token] of scores.tokens.entries()) {
    const value = scores.token_logprobs[i], top = scores.top_logprobs[i], offset = scores.text_offset[i];
    check(text(token) && count(offset) && offset >= (target.logprobs.text_offset.at(-1) ?? 0) &&
      (value === null ? top === null : valid(value) && object(top) && Object.hasOwn(top, token) &&
        Object.keys(top).every(text) && Object.values(top).every(valid)), 'invalid completion logprobs');
    for (const key of columns) target.logprobs[key].push(scores[key][i]);
  }
}

function collect(source, expected, observed) {
  const {model, size, stream, usage:include, scores} = expected;
  const rows = new Map();
  let identity, usage, received = 0;
  for (const part of stream ? events(source) : [json(source)]) {
    if (observed !== undefined) {
      check(isDeepStrictEqual(part, stream ? observed[received] : observed), 'SDK and wire differ');
    }
    ++received;
    check(part.object === 'text_completion' && part.model === model && text(part.id) && part.id &&
      (expected.id === undefined || part.id === expected.id) &&
      count(part.created) && Array.isArray(part.choices) && !Object.hasOwn(part, 'error'),
      'invalid completion identity');
    identity ??= {id:part.id, created:part.created, model, object:part.object};
    check(part.id === identity.id && part.created === identity.created, 'completion identity changed');
    check(!usage, 'chunk after aggregate usage');
    if (!stream) usage = usageOf(part.usage, expected);
    else if (!part.choices.length) {
      check(include && rows.size === size && [...rows.values()].every(r => r.finish_reason),
        'unexpected or early usage');
      usage = usageOf(part.usage, expected);
      continue;
    } else {
      check(include ? part.usage === null : !Object.hasOwn(part, 'usage'), 'invalid chunk usage');
    }
    for (const row of part.choices) {
      check(object(row) && count(row.index) && row.index < size && text(row.text) &&
        (stream || row.index === rows.size), 'invalid choice');
      const target = rows.get(row.index) ?? {index:row.index, text:'', logprobs:null, finish_reason:null};
      check(!target.finish_reason, 'choice after finish');
      if (row.logprobs !== null) {
        check(scores, 'unexpected logprobs');
        appendScores(target, row.logprobs);
      } else if (scores) {
        check(stream && !rows.has(row.index) && !row.text && row.finish_reason === null,
          'missing logprobs');
      }
      target.text += row.text;
      check((stream && row.finish_reason === null) ||
        ['stop', 'length', 'content_filter'].includes(row.finish_reason), 'invalid finish reason');
      target.finish_reason = row.finish_reason;
      rows.set(row.index, target);
    }
  }
  if (stream && observed !== undefined) check(received === observed.length, 'SDK chunk count');
  const choices = [...rows.values()].sort((a,b) => a.index - b.index);
  check(choices.length === size && choices.every(row => row.finish_reason), 'incomplete choices');
  check(!include || usage, 'missing aggregate usage');
  for (const row of choices) {
    const prompt = expected.prompts[Math.floor(row.index / expected.n)];
    const prefix = !expected.echo ? '' : text(prompt) ? prompt : prompt.length ? null : '';
    if (prefix === null) continue;  // Token IDs require the model decoder.
    check(!expected.limit || usage?.completion_tokens === 0 ? row.text === prefix :
      row.text.startsWith(prefix), 'completion text disagrees with prompt or budget');
  }
  return {...identity, choices, ...(usage && {usage})};
}

export function combineChunks(chunks, source, request) {
  const expected = plan(request);
  check(expected.stream && Array.isArray(chunks), 'expected a streaming request and SDK chunks');
  return collect(source, expected, chunks);
}

export async function readCompletion(wire, request, captured, observed) {
  const expected = plan(request);
  const media = expected.stream ? 'text/event-stream' : 'application/json';
  const source = await responseText(wire, media, captured);
  return collect(source, expected, observed);
}

/** One POST, including when stream=true. Never returns a partial answer. */
export async function createCompletion(client, request, {signal} = {}) {
  const body = structuredClone(request);
  plan(body);
  const wire = await singleWriteClient(client).post('/completions', {body, signal}).asResponse();
  return readCompletion(wire, body);
}
