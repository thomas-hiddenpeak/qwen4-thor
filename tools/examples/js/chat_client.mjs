// Node consumer for Q4T's parsed text profile. The caller executes tools.
import { createHash, randomBytes } from 'node:crypto';
import { isDeepStrictEqual } from 'node:util';
import { isIP } from 'node:net';
import { domainToASCII, domainToUnicode } from 'node:url';
import { completeBodyLength, nodeFetch } from './node_transport.mjs';

export const MAX_RESPONSE_BYTES = 8 * 1024 * 1024;
export const MAX_EVENT_BYTES = 1024 * 1024;
export const MAX_TOOL_CALLS = 128;
const MAX_REQUEST_VALUES = 65536;
const MAX_GENERATED_CITATIONS = 4096;
// The minimal Chat envelope costs 10 JSON values and each citation costs
// 13, counting keys. Check the full outgoing body separately.
const MAX_HISTORY_CITATIONS = Math.floor((MAX_REQUEST_VALUES - 10) / 13);
const MAX_REQUEST_TIMEOUT_MS = 10_800_000;
const NETWORK_GRACE_MS = 10_000;

export class ProtocolError extends Error {}
export class RemoteError extends Error {
  constructor(error) {
    super(error.message);
    this.remote = error;
  }
}
export function requireValue(value, message) {
  if (!value) throw new ProtocolError(message);
}
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const integer = value => Number.isSafeInteger(value) && value >= 0;
// Explicit exact JSON data uses the JS engine's raw-JSON serialization;
// SDK JSON.stringify therefore sends numeric tokens, never quoted strings.
export class ExactJsonNumber {
  constructor(lexeme) {
    requireValue(typeof lexeme === 'string' && lexeme.length <= 16384 &&
      /^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?$/.test(lexeme),
    'invalid exact JSON number');
    this.lexeme = lexeme;
    Object.freeze(this);
  }
  toJSON() {
    requireValue(typeof JSON.rawJSON === 'function', 'exact numbers require JSON.rawJSON');
    return JSON.rawJSON(this.lexeme);
  }
  toString() { return this.lexeme; }
}

function decimalIdentity(token) {
  let negative = token.startsWith('-');
  const [mantissa, exponent = '0'] = token.replace(/^-/, '').toLowerCase().split('e');
  const fraction = (mantissa.split('.')[1] ?? '').length;
  let digits = mantissa.replace('.', '').replace(/^0+/, '');
  if (!digits) return '0';
  let zeros = 0;
  while (digits[digits.length - 1 - zeros] === '0') zeros++;
  digits = digits.slice(0, digits.length - zeros);
  return (negative ? '-' : '') + digits + 'e' +
    (BigInt(exponent) - BigInt(fraction) + BigInt(zeros));
}

const tokenScore = Symbol('Chat token probability');
function childFields(fields, key) {
  return fields && Object.hasOwn(fields, key) ? fields[key] : null;
}

function scoreValue(token) {
  // A nonzero score may round to a whole number, but never to zero.
  const value = Number(token);
  requireValue(Number.isFinite(value) && value <= 0 && (value !== 0 || exactInteger(token)),
    'invalid token logprob');
  return value;
}

function clone(value, nodeLimit = MAX_REQUEST_VALUES, countKeys = false, shape = null) {
  let nodes = 0;
  function copy(item, depth, fields) {
    requireValue(depth <= 64 && ++nodes <= nodeLimit, 'JSON complexity limit');
    if (item instanceof ExactJsonNumber || typeof item === 'bigint') {
      const exact = new ExactJsonNumber(item instanceof ExactJsonNumber ? item.lexeme : item.toString());
      return fields === tokenScore ? scoreValue(exact.lexeme) : exact;
    }
    if (item === null || typeof item === 'boolean') return item;
    if (typeof item === 'string') return text(item, 'invalid JSON string');
    if (typeof item === 'number') {
      requireValue(Number.isFinite(item) && (fields === tokenScore || !Number.isInteger(item) || Number.isSafeInteger(item)),
        'use BigInt or ExactJsonNumber for integers beyond the safe range');
      return item;
    }
    if (Array.isArray(item)) {
      requireValue(Object.keys(item).length === item.length, 'invalid JSON array');
      return Array.from(item, v => copy(v, depth + 1, childFields(fields, 0)));
    }
    requireValue(object(item) && [Object.prototype, null].includes(Object.getPrototypeOf(item)) &&
      Object.getOwnPropertySymbols(item).length === 0, 'value must be JSON');
    const result = {};
    for (const [key, child] of Object.entries(item)) {
      if (countKeys) requireValue(++nodes <= nodeLimit, 'JSON complexity limit');
      text(key, 'invalid JSON key');
      Object.defineProperty(result, key, { value: copy(child, depth + 1, childFields(fields, key)),
        enumerable: true, writable: true, configurable: true });
    }
    return result;
  }
  return copy(value, 0, shape);
}

// Native request parsing charges both object keys and values. Keep this
// separate from the response reader, including token previews.
function cloneRequest(value, reserved = 0) {
  return clone(value, MAX_REQUEST_VALUES - reserved, true);
}

export function stringifyJson(value) {
  const encoded = JSON.stringify(cloneRequest(value));
  requireValue(Buffer.byteLength(encoded) <= 16 * 1024 * 1024, 'JSON exceeds 16 MiB');
  return encoded;
}
function text(value, message, nonempty = false) {
  requireValue(typeof value === 'string' && value.isWellFormed() && (!nonempty || value.length), message);
  return value;
}
function fields(value, allowed) {
  requireValue(object(value) && Object.keys(value).every(key => allowed.includes(key)), 'unsupported object field');
}

function exactInteger(token) {
  const [mantissa, exponent = '0'] = token.toLowerCase().replace(/^-/, '').split('e');
  const fraction = (mantissa.split('.')[1] ?? '').length;
  const digits = mantissa.replace('.', '');
  if (/^0+$/.test(digits)) return true;
  const shift = Number(exponent) - fraction;
  return shift >= 0 || (digits.length + shift > 0 && /^0+$/.test(digits.slice(digits.length + shift)));
}

function integerExponent(token) {
  const exponent = Number(token.split(/[eE]/)[1] ?? 0);
  return exponent >= -2147483648 && exponent <= 2147483647;
}

export function parseJson(source, { exactNumbers = false } = {}) {
  return readJsonValue(source, exactNumbers, 65536);
}

function readJsonValue(source, exactNumbers, nodeLimit, budget = null, shape = null) {
  // JSON.parse alone discards duplicate keys and rounds near-integer lexemes.
  text(source, 'JSON must be Unicode text');
  let offset = 0, nodes = 0, stringBytes = 0;
  const whitespace = () => { while (/[ \t\r\n]/.test(source[offset] ?? 'x')) offset++; };
  function string() {
    const start = offset++;
    while (offset < source.length) {
      const char = source[offset++];
      if (char === '\\') { offset++; continue; }
      if (char === '"') {
        let value;
        try {
          value = JSON.parse(source.slice(start, offset));
        } catch (error) {
          if (!(error instanceof SyntaxError)) throw error;
          throw new ProtocolError('invalid JSON string');
        }
        text(value, 'invalid Unicode JSON string');
        stringBytes += Buffer.byteLength(value);
        requireValue(stringBytes <= MAX_RESPONSE_BYTES, 'JSON string byte limit');
        return value;
      }
    }
    throw new ProtocolError('unterminated JSON string');
  }
  function value(depth, fields) {
    requireValue(depth <= 64 && ++nodes <= nodeLimit, 'JSON complexity limit');
    whitespace();
    const char = source[offset];
    if (char === '"') return string();
    if (char === '{' || char === '[') {
      if (budget) requireValue(depth < 64, budget + ' depth limit');
      offset++;
      const mapping = char === '{', end = mapping ? '}' : ']';
      const result = mapping ? Object.create(null) : [], seen = new Set();
      whitespace();
      if (source[offset] === end) { offset++; return result; }
      while (true) {
        let key;
        if (mapping) {
          if (budget) requireValue(++nodes <= nodeLimit, budget + ' value limit');
          requireValue(source[offset] === '"', 'expected JSON object key');
          key = string(); whitespace();
          requireValue(!seen.has(key) && source[offset++] === ':', 'duplicate key or missing colon');
          seen.add(key);
        }
        const item = value(depth + 1, childFields(fields, mapping ? key : 0));
        if (mapping) result[key] = item; else result.push(item);
        whitespace();
        if (source[offset] === end) { offset++; return result; }
        requireValue(source[offset++] === ',', 'missing JSON separator');
        whitespace();
      }
    }
    for (const [word, result] of [['true', true], ['false', false], ['null', null]]) {
      if (source.startsWith(word, offset)) { offset += word.length; return result; }
    }
    const token = /^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?/.exec(source.slice(offset))?.[0];
    requireValue(token && token.length <= 16384, 'invalid or over-budget JSON number');
    offset += token.length;
    if (fields === tokenScore) return scoreValue(token);
    const result = Number(token);
    if (exactNumbers && (!Number.isFinite(result) ||
        (Number.isInteger(result) && !Number.isSafeInteger(result)) ||
        decimalIdentity(token) !== decimalIdentity(String(result))))
      return new ExactJsonNumber(token);
    requireValue(Number.isFinite(result), 'nonfinite JSON number');
    if (fields === true && result === 0)
      requireValue(integerExponent(token), 'Chat integer exponent out of range');
    if (Number.isInteger(result)) {
      requireValue(Number.isSafeInteger(result) && exactInteger(token), 'unsafe or rounded integer');
    }
    return result;
  }
  const result = value(0, shape); whitespace();
  requireValue(offset === source.length, 'trailing JSON data');
  // Return ordinary dictionaries without interpreting __proto__ as setters.
  return clone(result, nodeLimit, false, shape);
}

function usage(value, choiceCount = 1) {
  requireValue(object(value), 'missing usage');
  for (const key of ['prompt_tokens', 'completion_tokens', 'total_tokens']) {
    requireValue(integer(value[key]), 'invalid usage ' + key);
  }
  requireValue(value.total_tokens === value.prompt_tokens + value.completion_tokens, 'usage total mismatch');
  const details = value.completion_tokens_details, budget = value.q4t_thinking_budget;
  if (Object.hasOwn(value, 'completion_tokens_details')) {
    requireValue(object(details), 'invalid completion token details');
    for (const key of ['reasoning_tokens', 'audio_tokens', 'text_tokens']) if (Object.hasOwn(details, key))
      requireValue(integer(details[key]) && details[key] <= value.completion_tokens, 'completion token detail mismatch');
  }
  if (details && ('accepted_prediction_tokens' in details || 'rejected_prediction_tokens' in details)) {
    requireValue(integer(details.accepted_prediction_tokens) && integer(details.rejected_prediction_tokens) &&
      details.accepted_prediction_tokens + details.rejected_prediction_tokens <= value.completion_tokens,
    'prediction usage mismatch');
  }
  if (Object.hasOwn(value, 'q4t_thinking_budget')) {
    requireValue(object(budget) && details && ['limit', 'consumed', 'forced_closure_tokens'].every(k => integer(budget[k])), 'invalid thinking budget usage');
    requireValue(budget.consumed <= budget.limit * choiceCount && budget.limit <= 2147483647 &&
      budget.forced_closure_tokens <= 14 * choiceCount && budget.consumed + budget.forced_closure_tokens === details.reasoning_tokens,
    'thinking budget usage mismatch');
  }
  if (Object.hasOwn(value, 'prompt_tokens_details')) {
    const prompt = value.prompt_tokens_details;
    requireValue(object(prompt), 'invalid prompt token details');
    for (const key of ['cached_tokens', 'audio_tokens', 'text_tokens', 'image_tokens', 'cache_write_tokens']) {
      if (Object.hasOwn(prompt, key)) {
        requireValue(integer(prompt[key]) && prompt[key] <= value.prompt_tokens, 'prompt token detail mismatch');
      }
    }
  }
  const preparation = value.q4t_audio_preparation;
  if (Object.hasOwn(value, 'q4t_audio_preparation')) {
    requireValue(object(preparation) &&
      ['input_tokens', 'output_tokens', 'audio_tokens'].every(key => integer(preparation[key])),
    'invalid audio preparation usage');
    requireValue(preparation.audio_tokens > 0 && preparation.audio_tokens <= preparation.input_tokens &&
      preparation.input_tokens <= value.prompt_tokens && preparation.output_tokens <= value.completion_tokens &&
      Number.isSafeInteger(preparation.input_tokens + preparation.output_tokens),
    'invalid audio preparation token count');
    requireValue(value.prompt_tokens_details?.audio_tokens === preparation.audio_tokens,
      'inconsistent prompt audio tokens');
  }
  if (Object.hasOwn(value, 'q4t_audio_synthesis')) {
    const audio = value.q4t_audio_synthesis;
    fields(audio, ['input_tokens', 'output_tokens']);
    const remainingInput = value.prompt_tokens - (preparation?.input_tokens ?? 0);
    const remainingOutput = value.completion_tokens - (preparation?.output_tokens ?? 0);
    requireValue(integer(audio.input_tokens) && audio.input_tokens <= remainingInput &&
      integer(audio.output_tokens) && audio.output_tokens <= remainingOutput &&
      (details?.audio_tokens ?? 0) <= audio.output_tokens, 'audio synthesis usage mismatch');
  }
  return clone(value);
}

function toolId(value) {
  text(value, 'missing tool ID', true);
  requireValue(Buffer.byteLength(value) <= 256, 'tool ID exceeds 256 bytes');
  return value;
}

// Modern function names follow ValidInputName. Legacy and custom names are narrower.
function toolName(value, kind) {
  text(value, 'missing tool name', true);
  if (kind === 'function')
    requireValue(Buffer.byteLength(value) <= 256 && !/[\x00-\x1f\x7f<>]/.test(value), 'invalid function name');
  else
    requireValue(value.length <= 64 && !/[^A-Za-z0-9_-]/.test(value), 'invalid ' + kind + ' name');
  return value;
}

function argumentText(raw) {
  text(raw, 'arguments must be JSON text');
  requireValue(Buffer.byteLength(raw) <= 16 * 1024 * 1024, 'tool argument byte limit');
  return raw;
}

function argumentsObject(raw) {
  // kSchemaJsonLimits also counts keys and empty containers at the depth limit.
  const result = readJsonValue(argumentText(raw), true, 65536, 'tool argument');
  requireValue(object(result) && !numeric(result), 'arguments must encode an object');
  return result;
}

function citationLength(content) {
  // Count original Unicode characters once, including refusal parts.
  let length = 0;
  function count(value) {
    for (const _ of text(value, 'invalid citation text')) length++;
  }
  if (typeof content === 'string') count(content);
  else {
    requireValue(Array.isArray(content) && content.length, 'citation needs message content');
    for (const part of content) count(part?.type === 'refusal' ? part.refusal : part?.text);
  }
  return length;
}

function savedInteger(value, error) {
  // cloneRequest preserves BigInt and exact number tokens in saved input.
  // Compare the value without changing the lexeme sent by the application.
  const exact = value instanceof ExactJsonNumber;
  const index = exact ? Number(value.lexeme) : value;
  if (exact && index === 0) {
    // The raw token is sent unchanged, including its signed exponent.
    requireValue(integerExponent(value.lexeme), error);
  }
  requireValue(integer(index) && (!exact || decimalIdentity(value.lexeme) === decimalIdentity(String(index))), error);
  return index;
}

function annotations(value, content, limit = MAX_GENERATED_CITATIONS) {
  requireValue(Array.isArray(value) && value.length <= limit, 'invalid annotation list');
  const length = value.length ? citationLength(content) : 0;
  for (const annotation of value) {
    fields(annotation, ['type', 'url_citation']);
    requireValue(annotation.type === 'url_citation', 'invalid annotation');
    const citation = annotation.url_citation;
    fields(citation, ['url', 'title', 'start_index', 'end_index']);
    // Match McpResourceUri for historical data. Never resolve the URI.
    const url = text(citation.url, 'missing citation URL', true);
    requireValue(Buffer.byteLength(url) <= 8192 && /^[A-Za-z][A-Za-z0-9+.-]*:/.test(url) &&
      !/[\x00-\x20\x7f]/.test(url), 'invalid citation URI');
    text(citation.title, 'invalid citation title');
    const error = 'citation offsets outside original text';
    const start = savedInteger(citation.start_index, error), end = savedInteger(citation.end_index, error);
    requireValue(start <= end && end <= length, error);
  }
}

function audioIdentity(key, value) {
  if (key === 'id') {
    requireValue(typeof value === 'string' && value.startsWith('audio_') &&
      value.length > 6 && value.length <= 256 && !/[^A-Za-z0-9_-]/.test(value), 'invalid audio id');
  } else {
    requireValue(savedInteger(value, 'invalid audio expiry') > 0, 'invalid audio expiry');
  }
}

function audioTranscript(value) {
  // Match chat_audio_history.cpp ValidTranscript after joining all deltas.
  text(value, 'invalid audio transcript', true);
  requireValue(!value.includes('\0') && Buffer.byteLength(value) <= (1 << 20), 'invalid audio transcript');
}

function audioMessage(value) {
  fields(value, ['id', 'expires_at', 'data', 'transcript']);
  audioIdentity('id', value.id);
  audioIdentity('expires_at', value.expires_at);
  audioTranscript(value.transcript);
  const data = text(value.data, 'missing audio data', true);
  requireValue(Buffer.from(data, 'base64').toString('base64') === data, 'invalid audio base64');
}

function appendAudioDelta(state, delta) {
  fields(delta, ['id', 'expires_at', 'data', 'transcript']);
  requireValue(Object.keys(delta).length > 0, 'empty audio delta');
  const audio = state.audio ??= { data: [], transcript: [] };
  for (const key of ['id', 'expires_at']) {
    if (!Object.hasOwn(delta, key)) continue;
    audioIdentity(key, delta[key]);
    requireValue(!Object.hasOwn(audio, key) || audio[key] === delta[key], 'audio identity changed');
    audio[key] = delta[key];
  }
  if (Object.hasOwn(delta, 'data')) audio.data.push(text(delta.data, 'invalid audio data', true));
  if (Object.hasOwn(delta, 'transcript')) audio.transcript.push(text(delta.transcript, 'invalid audio transcript'));
}

function audioExpiryOnly(delta) {
  return object(delta) && Object.keys(delta).length === 1 && object(delta.audio) &&
    Object.keys(delta.audio).length === 1 && Object.hasOwn(delta.audio, 'expires_at');
}

function message(value, checkArguments = argumentsObject) {
  fields(value, ['role', 'content', 'refusal', 'reasoning', 'reasoning_content', 'tool_calls', 'function_call', 'annotations', 'audio']);
  requireValue(value.role === 'assistant' && Object.hasOwn(value, 'content'), 'expected assistant message');
  if (value.content !== null) text(value.content, 'invalid content');
  if (value.annotations != null) annotations(value.annotations, value.content);
  if (value.audio != null) audioMessage(value.audio);
  if (value.refusal != null) text(value.refusal, 'invalid refusal');
  const reasoning = ['reasoning', 'reasoning_content'].filter(k => value[k] != null);
  requireValue(reasoning.length <= 1, 'mixed reasoning fields');
  for (const key of reasoning) text(value[key], 'invalid reasoning');
  const calls = value.tool_calls ?? [];
  requireValue(Array.isArray(calls) && calls.length <= MAX_TOOL_CALLS, 'invalid tool batch');
  const ids = new Set();
  if (value.function_call != null) {
    requireValue(!calls.length, 'mixed call dialects');
    fields(value.function_call, ['name', 'arguments']);
    toolName(value.function_call.name, 'legacy');
    checkArguments(value.function_call.arguments);
  }
  for (const call of calls) {
    requireValue(['function', 'custom'].includes(call?.type), 'invalid tool type');
    const kind = call.type, key = kind === 'custom' ? 'input' : 'arguments';
    fields(call, ['id', 'type', kind]);
    requireValue(!ids.has(toolId(call.id)), 'duplicate tool ID');
    ids.add(call.id);
    fields(call[kind], ['name', key]);
    toolName(call[kind].name, kind);
    if (kind === 'custom') text(call.custom.input, 'custom input must be text');
    else checkArguments(call.function.arguments);
  }
  return clone(value);
}

function logprobs(value) {
  if (value == null) return null;
  fields(value, ['content', 'refusal']);
  function token(item, top) {
    fields(item, top ? ['token', 'logprob', 'bytes'] : ['token', 'logprob', 'bytes', 'top_logprobs']);
    text(item.token, 'invalid probability token');
    requireValue(typeof item.logprob === 'number' && Number.isFinite(item.logprob) && item.logprob <= 0,
      'invalid token logprob');
    requireValue(item.bytes === null || (Array.isArray(item.bytes) &&
      item.bytes.every(byte => integer(byte) && byte <= 255)), 'invalid token bytes');
    if (!top) {
      requireValue(Array.isArray(item.top_logprobs) && item.top_logprobs.length <= 20, 'invalid top_logprobs');
      for (const alternative of item.top_logprobs) token(alternative, true);
    }
  }
  for (const key of ['content', 'refusal']) {
    requireValue(value[key] === null || Array.isArray(value[key]), 'invalid logprobs list');
    for (const item of value[key] ?? []) token(item, false);
  }
  return clone(value, MAX_REQUEST_VALUES, false, chatScores);
}

const textCategories = new Set(['harassment', 'harassment/threatening', 'hate', 'hate/threatening',
  'illicit', 'illicit/violent', 'sexual/minors']);
const moderationCategories = [...textCategories, 'self-harm', 'self-harm/instructions',
  'self-harm/intent', 'sexual', 'violence', 'violence/graphic'].sort();

function moderationMetadata(value = {}) {
  const result = {};
  const models = [];
  if (value.moderation != null) {
    const reports = value.moderation;
    requireValue(object(reports) && Object.keys(reports).length === 2 &&
      Object.hasOwn(reports, 'input') && Object.hasOwn(reports, 'output'), 'invalid moderation directions');
    for (const report of Object.values(reports)) {
      requireValue(object(report), 'invalid moderation report');
      if (report.type === 'error') {
        const code = text(report.code, 'missing moderation error code', true);
        const detail = text(report.message, 'missing moderation error message', true);
        requireValue(Object.keys(report).length === 3 && Buffer.byteLength(code) <= 128 &&
          Buffer.byteLength(detail) <= 1024, 'invalid moderation error');
        continue;
      }
      requireValue(Object.keys(report).length === 3 && report.type === 'moderation_results' &&
        Array.isArray(report.results) && report.results.length === 1,
      'expected one moderation result per direction');
      models.push(text(report.model, 'missing moderation model', true));
      for (const item of report.results) {
        requireValue(object(item) && Object.keys(item).length === 6 &&
          item.type === 'moderation_result' && item.model === report.model &&
          typeof item.flagged === 'boolean', 'invalid moderation result');
        const categories = item.categories, scores = item.category_scores, applied = item.category_applied_input_types;
        requireValue([categories, scores, applied].every(map => object(map) &&
          isDeepStrictEqual(Object.keys(map).sort(), moderationCategories)), 'incomplete moderation categories');
        requireValue(Object.values(categories).every(v => typeof v === 'boolean') &&
          Object.values(categories).some(Boolean) === item.flagged &&
          Object.values(scores).every(v => typeof v === 'number' && Number.isFinite(v) && v >= 0 && v <= 1) &&
          Object.entries(applied).every(([key, types]) => Array.isArray(types) && types.length <= 2 &&
            new Set(types).size === types.length && types.every(t => ['text', 'image'].includes(t)) &&
            !(textCategories.has(key) && types.includes('image')) &&
            (types.length || (!categories[key] && scores[key] === 0))),
        'invalid moderation scores or modalities');
      }
    }
    result.moderation = clone(reports);
  }
  if (value.q4t_moderation_usage != null) {
    const usage = value.q4t_moderation_usage;
    requireValue(object(usage) && Object.keys(usage).length === 3 &&
      ['input_tokens', 'output_tokens', 'model_steps'].every(k => integer(usage[k])) &&
      usage.model_steps <= 2 && usage.output_tokens <= 1024, 'invalid moderation usage');
    requireValue(new Set(models).size <= 1 && models.length <= usage.model_steps &&
      usage.input_tokens >= models.length && usage.output_tokens >= models.length,
    'inconsistent moderation reports and usage');
    result.q4t_moderation_usage = clone(usage);
  }
  return result;
}

// Preserve fragment boundaries for validation without adding wire fields.
const extendedNames = new WeakMap();

function checkStreamNames(names, declared) {
  for (const [kind, name] of names ?? [])
    requireValue(declared.get(name) !== kind, 'declared tool name changed after input began');
}

function toolIdentity(tool) {
  const type = tool?.type;
  requireValue(object(tool) && ['function', 'custom'].includes(type) && object(tool[type]), 'invalid tool type');
  return [toolName(tool[type].name, type), type];
}

function checkDeclaration(type, spec) {
  if (Object.hasOwn(spec, 'description')) text(spec.description, 'invalid tool description');
  if (type === 'function') {
    fields(spec, ['name', 'description', 'parameters', 'strict']);
    requireValue(spec.strict == null || typeof spec.strict === 'boolean', 'invalid function declaration');
    const params = spec.parameters;
    // Exact numeric tokens have an object wrapper until JSON serialization.
    const mapping = value => object(value) && !(value instanceof ExactJsonNumber);
    if (Object.hasOwn(spec, 'parameters'))
      requireValue(mapping(params) && (!Object.hasOwn(params, 'properties') || mapping(params.properties)),
        'invalid tool parameters');
    return;
  }
  fields(spec, ['name', 'description', 'format']);
  if (!Object.hasOwn(spec, 'format')) return;
  const fmt = spec.format;
  if (fmt?.type === 'text') return fields(fmt, ['type']);
  fields(fmt, ['type', 'grammar']);
  requireValue(fmt.type === 'grammar', 'invalid custom format');
  fields(fmt.grammar, ['syntax', 'definition']);
  requireValue(['regex', 'lark'].includes(fmt.grammar.syntax), 'invalid custom grammar');
  const definition = text(fmt.grammar.definition, 'missing grammar definition', true);
  requireValue(Buffer.byteLength(definition) <= 16384, 'custom grammar exceeds limit');
}

function toolDeclarations(request) {
  const legacy = request.functions != null || request.function_call != null;
  requireValue(!legacy || (request.tools == null && request.tool_choice == null), 'mixed tool controls');
  const parallel = Object.hasOwn(request, 'parallel_tool_calls') ? request.parallel_tool_calls : !legacy;
  requireValue(typeof parallel === 'boolean', 'invalid tool parallelism');
  const definitions = (legacy ? request.functions : request.tools) ?? [];
  requireValue(Array.isArray(definitions) && definitions.length <= 128 &&
    (request.functions == null || definitions.length), 'invalid tool declarations');
  const tools = legacy ? definitions.map(t => ({ type: 'function', function: t })) : definitions;
  const declared = new Map();
  for (const tool of tools) {
    const [name, type] = toolIdentity(tool);
    fields(tool, ['type', type]);
    if (legacy) toolName(name, 'legacy');
    checkDeclaration(type, tool[type]);
    requireValue(!declared.has(name), 'ambiguous tool names');
    declared.set(name, type);
  }
  return { legacy, legacyOutput: legacy && !parallel, parallel, tools, declared };
}

function parsedChat(request) {
  const prompt = Object.hasOwn(request, 'prompt');
  const parsed = Object.hasOwn(request, 'parse_response') ? request.parse_response : !prompt;
  requireValue(typeof parsed === 'boolean' && !(prompt && parsed), 'invalid parse_response');
  return parsed;
}

function checkRawChoice(request, message, finish) {
  if (!parsedChat(request)) {
    requireValue(!message.tool_calls?.length && !['tool_calls', 'function_call'].includes(finish) &&
      ['function_call', 'reasoning', 'reasoning_content', 'refusal'].every(k => message[k] == null),
    'parsed fields in raw Chat output');
  }
}

// Use the same policy before I/O and on independent offline receipts.
function toolPolicy(request) {
  const declarations = toolDeclarations(request);
  const { legacy, legacyOutput, tools, declared } = declarations;
  if (!parsedChat(request)) checkRawControls(request, tools);
  let { parallel } = declarations;

  function reference(tool) {
    const [name, type] = toolIdentity(tool);
    fields(tool, ['type', type]);
    fields(tool[type], ['name']);
    return [name, type];
  }

  let selected = legacy ? request.function_call : request.tool_choice;
  requireValue(legacy || selected !== null, 'null tool_choice requires legacy controls');
  if (legacy && object(selected)) selected = {type:'function', function:selected};
  let allowed, required;
  if (selected?.type === 'allowed_tools') {
    fields(selected, ['type', 'allowed_tools']);
    const policy = selected.allowed_tools;
    fields(policy, ['mode', 'tools']);
    requireValue(['auto', 'required'].includes(policy.mode) && Array.isArray(policy.tools) &&
      policy.tools.length <= 128, 'invalid allowed tools');
    allowed = new Map(policy.tools.map(reference));
    requireValue(allowed.size === policy.tools.length, 'ambiguous allowed tools');
    required = policy.mode === 'required';
  } else if (object(selected)) {
    allowed = new Map([reference(selected)]);
    required = true;
    parallel = false;
  } else {
    requireValue(selected == null || ['none', 'auto'].includes(selected) ||
      (!legacy && selected === 'required'), 'invalid tool choice');
    allowed = selected === 'none' ? new Map() : declared;
    required = selected === 'required';
  }
  for (const [name, type] of allowed) requireValue(declared.get(name) === type, 'unknown selected tool');
  requireValue(!required || allowed.size > 0, 'missing required tool declaration');

  // The planner compiles every declared name before applying a nonempty subset.
  if (allowed.size && (required || object(selected) || !parallel ||
      ['json_object', 'json_schema'].includes(request.response_format?.type) ||
      tools.some(t => t.type === 'custom' || t.function.strict === true))) {
    for (const name of declared.keys()) toolName(name, 'constrained');
  }
  return { legacyOutput, parallel, tools, declared, allowed, required };
}

// Check the whole batch before exposing any complete reply to the application.
// Business validation and execution rights still belong to prepareToolCalls.
export function validateToolSelection(request, result, { preserveToolArguments = false } = {}) {
  const { legacyOutput, parallel, tools, declared, allowed, required } = toolPolicy(request);
  const byName = new Map(tools.map(t => [t[t.type].name, t[t.type]])), checks = new Map();
  for (const {message, finish_reason:finish} of result.choices ?? [result]) {
    // This public check is also used on offline wire data.
    checkRawChoice(request, message, finish);
    checkStreamNames(extendedNames.get(message), declared);
    if (['length', 'content_filter'].includes(finish) || message.refusal != null) continue;
    if (finish === 'stop') {
      requireValue(!required, 'missing required tool call');
      continue;
    }
    requireValue(finish === (legacyOutput ? 'function_call' : 'tool_calls'), 'wrong tool response dialect');
    const calls = invocationCalls(message);
    requireValue(parallel || calls.length === 1, 'unexpected parallel tool calls');
    for (const call of calls) {
      const [name, type] = toolIdentity(call);
      requireValue(allowed.get(name) === type, 'tool outside request selection');
      const spec = byName.get(name);
      if (type !== 'function' || spec.strict === false || (spec.parameters == null && spec.strict !== true)) continue;
      if (!checks.has(name)) checks.set(name,
        schemaCheck(spec.parameters ?? { type: 'object', additionalProperties: false },
          'tool arguments do not match the request'));
      const raw = call.function.arguments;
      if (preserveToolArguments) {
        // Only malformed input can be kept for explicit error feedback.
        try { argumentsObject(raw); }
        catch (error) {
          if (error instanceof ProtocolError || error instanceof SyntaxError) continue;
          throw error;
        }
      }
      checks.get(name)(structuredObject(raw));
    }
  }
}

function schemaRef(root, ref) {
  requireValue(typeof ref === 'string' && ref.startsWith('#'), 'invalid local schema reference');
  if (ref === '#') return root;
  let pointer;
  try { pointer = decodeURIComponent(ref.slice(1)); }
  catch { throw new ProtocolError('invalid local schema reference'); }
  requireValue(pointer.startsWith('/'), 'invalid local schema reference');
  let node = root;
  for (const token of pointer.slice(1).split('/')) {
    requireValue(!/~(?![01])/.test(token), 'invalid schema pointer escape');
    const key = token.replaceAll('~1', '/').replaceAll('~0', '~');
    if (Array.isArray(node)) {
      requireValue(/^[0-9]{1,20}$/.test(key) && Number(key) < node.length, 'invalid schema pointer index');
      node = node[Number(key)];
    } else {
      requireValue(object(node) && Object.hasOwn(node, key), 'unknown schema reference');
      node = node[key];
    }
  }
  return node;
}

const numeric = v => Number.isFinite(v) || v instanceof ExactJsonNumber || typeof v === 'bigint';
function decimal(value) {
  requireValue(numeric(value), 'invalid schema number');
  const [coefficient, power = '0'] = decimalIdentity(String(value)).split('e');
  const sign = coefficient === '0' ? 0 : coefficient.startsWith('-') ? -1 : 1;
  return { sign, digits: coefficient.replace(/^-/, ''), power: BigInt(power) };
}

function compare(a, b) {
  if (a.sign !== b.sign) return a.sign - b.sign;
  const order = BigInt(a.digits.length - b.digits.length) + a.power - b.power;
  if (order) return order < 0n ? -a.sign : a.sign;
  // At the same magnitude a proper prefix is smaller after trimming zeros.
  return a.digits === b.digits ? 0 : a.digits < b.digits ? -a.sign : a.sign;
}

function multiple(a, b) {
  if (b.sign <= 0) return false;
  if (!a.sign) return true;
  // Native exponents are bounded to 10**6 plus at most 16384 coefficient digits.
  requireValue([a, b].every(n => n.power >= -1016384n && n.power <= 1016384n), 'schema exponent limit');
  if (a.power < b.power) return false;
  const divisor = BigInt(b.digits);
  let remainder = BigInt(a.digits) % divisor, factor = 10n;
  // Bound the work by the size of the exponent, never the expanded integer.
  for (let e = a.power - b.power; e > 0n && remainder; e >>= 1n) {
    if (e & 1n) remainder = remainder * factor % divisor;
    factor = factor * factor % divisor;
  }
  return !remainder;
}

// BEGIN shared receipt strings (also shipped as standalone Responses reader)
// Match src/server/schema_string.cpp locally. No DNS, locale or network I/O.
const leapDates = new Set(`
1972-06-30 1972-12-31 1973-12-31 1974-12-31 1975-12-31 1976-12-31 1977-12-31
1978-12-31 1979-12-31 1981-06-30 1982-06-30 1983-06-30 1985-06-30 1987-12-31
1989-12-31 1990-12-31 1992-06-30 1993-06-30 1994-06-30 1995-12-31 1997-06-30
1998-12-31 2005-12-31 2008-12-31 2012-06-30 2015-06-30 2016-12-31
`.trim().split(/\s+/));

function schemaClock(value, day) {
  const match = /^([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.[0-9]+)?(?:[Zz]|([+-])([0-9]{2}):([0-9]{2}))$/.exec(value);
  if (!match) return false;
  const [, h, m, s, sign, oh = 0, om = 0] = match;
  if (+h > 23 || +m > 59 || +oh > 23 || +om > 59) return false;
  if (s !== '60') return +s < 60;
  const offset = (oh * 60 + +om) * (sign === '-' ? -1 : 1);
  const utc = h * 60 + +m - offset;
  if ((utc + 1440) % 1440 !== 1439) return false;
  return !day || leapDates.has(new Date(day.getTime() + utc * 60000).toISOString().slice(0, 10));
}

function durationPart(text, order) {
  const part = /[0-9]+([A-Z])/y;
  let last;
  while (part.lastIndex < text.length) {
    const match = part.exec(text);
    if (!match) return false;
    const unit = order.indexOf(match[1]);
    if (unit < 0 || (last !== undefined && unit !== last + 1)) return false;
    last = unit;
  }
  return true;
}

function schemaIp(value, version) {
  return value.length <= 45 && !/[%\0]/.test(value) && isIP(value) === version;
}

function schemaBidi(chars) {
  // RFC 5893 §2. Among IDNA letters and digits in the RTL blocks, separate
  // the two digit classes from R/AL. N'Ko and Adlam digits are themselves R.
  const arabic = c => /[\u0660-\u0669\u{10d30}-\u{10d39}]/u.test(c);
  const european = c => /[0-9\u06f0-\u06f9]/.test(c);
  const rtl = c => /[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff\u{10800}-\u{10fff}\u{1e800}-\u{1efff}]/u.test(c) &&
    /[\p{L}\u05f3\u05f4\u06fd\u06fe\u07c0-\u07c9\u{1e950}-\u{1e959}]/u.test(c);
  if (!chars.some(rtl) && !chars.some(arabic)) return true;
  if (!rtl(chars[0]) || (chars.some(arabic) && chars.some(european))) return false;
  let validEnd = false;
  for (const c of chars) {
    if (/\p{Mn}/u.test(c)) continue;
    validEnd = rtl(c) || arabic(c) || european(c);
    if (!validEnd && /[\p{L}\p{Nd}\p{Mc}\u3007]/u.test(c)) return false;
  }
  return validEnd;
}

function schemaALabel(label) {
  // Validate a single A-label. The suffix keeps numeric labels out of URL IP parsing.
  const domain = label + '.invalid';
  const decoded = domainToUnicode(domain);
  if (!decoded || domainToASCII(decoded) !== domain) return false;
  const word = decoded.slice(0, -'.invalid'.length);
  if (!/[^\x00-\x7f]/.test(word) || /^[-\p{M}]|-$/u.test(word) ||
      /[\u0640\u07fa\u302e\u302f\u3031-\u3035\u303b\u1100-\u11ff\ua960-\ua97c\ud7b0-\ud7fb]/u.test(word) ||
      (/[٠-٩]/.test(word) && /[۰-۹]/.test(word))) return false;
  const chars = [...word];
  if (!schemaBidi(chars) || (chars[2] === '-' && chars[3] === '-')) return false;
  // Apply RFC 5892 CONTEXTO in addition to the URL implementation's joiner checks.
  return chars.every((c, i) => {
    if (c === '·') return chars[i-1] === 'l' && chars[i+1] === 'l';
    if (c === '͵') return /\p{Script=Greek}/u.test(chars[i+1] ?? '');
    if (c === '׳' || c === '״') return /\p{Script=Hebrew}/u.test(chars[i-1] ?? '');
    if (c === '・') return /[\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Han}]/u.test(word);
    return /^[-\p{Ll}\p{Lu}\p{Lo}\p{Nd}\p{Lm}\p{Mn}\p{Mc}ßς۽۾་〇\u200c\u200d]$/u.test(c);
  });
}

function schemaHost(value) {
  if (!value.length || value.length > 253 || /[^\x00-\x7f]/.test(value)) return false;
  return value.toLowerCase().split('.').every(label =>
    /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label) &&
    (!label.startsWith('xn--') || schemaALabel(label)));
}

function schemaEmail(value) {
  if (!value.length || value.length > 254 || /[^\x00-\x7f]/.test(value)) return false;
  let at;
  if (value.startsWith('"')) {
    const prefix = /^"(?:[ !#-\[\]-~]|\\[ -~])*"@/.exec(value);
    if (!prefix) return false;
    at = prefix[0].length - 1;
  } else {
    at = value.indexOf('@');
    if (!value.slice(0, at).split('.').every(s => /^[a-zA-Z0-9!#$%&'*+/=?^_`{|}~-]+$/.test(s))) return false;
  }
  if (at <= 0 || at > 64) return false;
  const domain = value.slice(at + 1);
  if (!domain.startsWith('[') || !domain.endsWith(']')) return schemaHost(domain);
  const literal = domain.slice(1, -1);
  if (/^ipv6:/i.test(literal)) return schemaIp(literal.slice(5), 6);
  return schemaIp(literal, 4) || /^[0-9a-zA-Z-]*[0-9a-zA-Z]:[!-Z^-~]+$/.test(literal);
}

function schemaFormatValid(fmt, value) {
  if (fmt === 'date' || fmt === 'date-time') {
    const prefix = value.slice(0, 10);
    if (!/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(prefix)) return false;
    const day = new Date(prefix + 'T00:00:00Z');
    if (!Number.isFinite(day.getTime()) || day.toISOString().slice(0, 10) !== prefix) return false;
    if (fmt === 'date') return value.length === 10;
    return value.length >= 20 && /[Tt]/.test(value[10]) && schemaClock(value.slice(11), day);
  }
  if (fmt === 'time') return schemaClock(value);
  if (fmt === 'duration') {
    if (value.length < 3 || value[0] !== 'P') return false;
    if (value.endsWith('W')) return /^P[0-9]+W$/.test(value);
    const t = value.indexOf('T');
    if (t < 0) return durationPart(value.slice(1), 'YMD');
    return t + 1 < value.length && durationPart(value.slice(1, t), 'YMD') &&
      durationPart(value.slice(t + 1), 'HMS');
  }
  if (fmt === 'uuid') return /^[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$/.test(value);
  if (fmt === 'ipv4' || fmt === 'ipv6') return schemaIp(value, fmt === 'ipv4' ? 4 : 6);
  if (fmt === 'hostname') return schemaHost(value);
  return fmt === 'email' && schemaEmail(value);
}

function literalMatches(value, pattern) {
  // Only compare anchored literals. Never compile an untrusted schema regex.
  const literal = pattern.slice(1, -1);
  if (!pattern.startsWith('^') || !pattern.endsWith('$') ||
      !/^(?:[^\\.*+?()[\]{}|^$]|\\[\\.*+?()[\]{}|^$/-])*$/.test(literal)) return true;
  return value === literal.replace(/\\(.)/g, '$1');
}
// END shared receipt strings

function sameJsonValue(value, expected, charge) {
  charge();
  if (numeric(value) || numeric(expected)) {
    if (value instanceof ExactJsonNumber) charge(value.lexeme.length);
    if (expected instanceof ExactJsonNumber) charge(expected.lexeme.length);
    return numeric(value) && numeric(expected) && !compare(decimal(value), decimal(expected));
  }
  if (Array.isArray(value)) return Array.isArray(expected) && value.length === expected.length &&
    value.every((v, i) => sameJsonValue(v, expected[i], charge));
  if (object(value)) {
    const keys = Object.keys(value);
    charge(keys.length);
    return object(expected) && keys.length === Object.keys(expected).length &&
      keys.every(k => Object.hasOwn(expected, k) && sameJsonValue(value[k], expected[k], charge));
  }
  if (typeof value === 'string') charge(value.length);
  return value === expected;
}

function schemaCheck(root, reason) {
  const targets = new Map();
  let remaining = 8 << 20;
  function charge(cost = 1) {
    remaining -= cost;
    requireValue(remaining >= 0, 'Chat schema work limit');
  }
  function resolve(ref) {
    if (!targets.has(ref)) {
      requireValue(typeof ref === 'string', 'invalid schema reference');
      charge(ref.length);
      targets.set(ref, schemaRef(root, ref));
    }
    return targets.get(ref);
  }
  function matches(value, node, hops = 0) {
    charge();
    if (typeof node === 'boolean') return node;
    requireValue(object(node) && hops < 64, 'invalid Chat schema traversal');
    if (value instanceof ExactJsonNumber) charge(value.lexeme.length);
    if (Object.hasOwn(node, '$ref') && !matches(value, resolve(node.$ref), hops + 1)) return false;
    if (Object.hasOwn(node, 'anyOf') && !node.anyOf.some(alt => matches(value, alt, hops + 1))) return false;
    if (Object.hasOwn(node, 'const') && !sameJsonValue(value, node.const, charge)) return false;
    if (Object.hasOwn(node, 'enum') && !node.enum.some(v => sameJsonValue(value, v, charge))) return false;
    const n = numeric(value) ? decimal(value) : null;
    if (Object.hasOwn(node, 'type')) {
      const types = Array.isArray(node.type) ? node.type : [node.type];
      const kind = n ? 'number' : value === null ? 'null' : Array.isArray(value) ? 'array' : typeof value;
      if (!types.includes(kind) && !(n && types.includes('integer') && n.power >= 0n)) return false;
    }
    if (n) return (node.minimum == null || compare(n, decimal(node.minimum)) >= 0) &&
      (node.maximum == null || compare(n, decimal(node.maximum)) <= 0) &&
      (node.exclusiveMinimum == null || compare(n, decimal(node.exclusiveMinimum)) > 0) &&
      (node.exclusiveMaximum == null || compare(n, decimal(node.exclusiveMaximum)) < 0) &&
      (node.multipleOf == null || multiple(n, decimal(node.multipleOf)));
    if (object(value)) {
      const required = node.required ?? [], props = node.properties ?? {};
      charge(required.length);
      if (required.some(k => !Object.hasOwn(value, k))) return false;
      return Object.keys(value).every(k => matches(value[k],
        Object.hasOwn(props, k) ? props[k] : node.additionalProperties ?? true));
    }
    if (Array.isArray(value)) return value.length >= (node.minItems ?? 0) &&
      value.length <= (node.maxItems ?? Infinity) && value.every(v => matches(v, node.items ?? true));
    if (typeof value === 'string') {
      const pattern = node.pattern ?? '';
      charge(value.length + pattern.length);
      let length = 0;
      for (const _ of value) length++;
      return length >= (node.minLength ?? 0) && length <= (node.maxLength ?? Infinity) &&
        (!Object.hasOwn(node, 'format') || schemaFormatValid(node.format, value)) &&
        literalMatches(value, pattern);
    }
    return true;
  }
  // A malformed root is still invalid on a tool or refusal turn.
  const seen = new Set();
  for (let node = root; ; node = resolve(node.$ref)) {
    requireValue(object(node) && !seen.has(node) && seen.size < 64, 'invalid response schema root');
    if (Object.hasOwn(node, 'required')) requireValue(Array.isArray(node.required) &&
      node.required.every(k => typeof k === 'string'), 'invalid response schema required keys');
    if (Object.hasOwn(node, 'properties')) requireValue(object(node.properties), 'invalid response schema properties');
    if (!Object.hasOwn(node, '$ref')) break;
    seen.add(node);
  }
  return value => {
    try { requireValue(matches(value, root), reason); }
    catch (error) {
      if (error instanceof TypeError || error instanceof RangeError) throw new ProtocolError(reason);
      throw error;
    }
  };
}

function structuredObject(content) {
  text(content, 'missing structured Chat content', true);
  requireValue(Buffer.byteLength(content) <= 1024 * 1024, 'structured Chat content too large');
  let value;
  try { value = readJsonValue(content, true, 65536, 'structured Chat'); }
  catch (error) {
    if (error instanceof SyntaxError) throw new ProtocolError('invalid structured Chat JSON');
    throw error;
  }
  requireValue(object(value) && !numeric(value), 'structured Chat content must be an object');
  return value;
}

function validateStructuredReceipt(request, result) {
  const fmt = request.response_format;
  if (fmt == null || fmt.type === 'text') return;
  requireValue(fmt.type === 'json_object' || (fmt.type === 'json_schema' && object(fmt.json_schema)),
    'invalid response format');
  const check = fmt.type === 'json_object' ? null :
    schemaCheck(fmt.json_schema.schema, 'structured Chat fields do not match the request');
  for (const { message, finish_reason: finish } of result.choices ?? [result]) {
    if (finish !== 'stop') continue;
    if (message.refusal != null) {
      requireValue(!message.content, 'structured answer mixed with refusal');
      continue;
    }
    const value = structuredObject(message.content ?? message.audio?.transcript);
    if (check) check(value);
  }
}

function validateLogprobsReceipt(request, result) {
  const enabled = request.logprobs ?? false;
  const top = request.top_logprobs ?? 0;
  requireValue(typeof enabled === 'boolean', 'invalid logprobs option');
  requireValue(request.top_logprobs == null || (enabled && integer(top) && top <= 20),
    'invalid top_logprobs option');
  for (const { message, finish_reason: finish, logprobs: scores } of result.choices ?? [result]) {
    if (!enabled || finish === 'content_filter') {
      requireValue(scores == null, 'unexpected Chat logprobs');
      continue;
    }
    // Spoken output may omit text. Pure tool turns may have no scores.
    // A boundary token keeps its original bytes and appears only once.
    const visible = message.content || (message.audio && !message.refusal);
    const content = scores?.content ?? [];
    const refusal = scores?.refusal ?? [];
    requireValue(!content.length || visible, 'unexpected Chat content logprobs');
    requireValue(!refusal.length || message.refusal, 'unexpected Chat refusal logprobs');
    requireValue(!(visible || message.refusal) || content.length || refusal.length,
      'missing requested Chat logprobs');
    for (const entries of [content, refusal]) {
      requireValue(entries.every(row => row.top_logprobs.length <= top),
        'Chat top_logprobs exceeds request');
    }
  }
}

function validateAudioReceipt(request, result) {
  const modes = request.modalities ?? ['text'];
  requireValue(Array.isArray(modes) && modes.length >= 1 && modes.length <= 2 &&
    modes.every(mode => ['audio', 'text'].includes(mode)) && new Set(modes).size === modes.length,
  'invalid audio modalities');
  const enabled = modes.includes('audio');
  requireValue(enabled ? object(request.audio) : request.audio == null,
    'audio options do not match modalities');
  const identities = new Set();
  for (const { message, finish_reason: finish } of result.choices ?? [result]) {
    const { audio, content } = message;
    // SynthesizeChatAudio skips filtered turns and choices with no utterance.
    const utterance = content || message.refusal;
    if (!enabled || finish === 'content_filter') {
      requireValue(audio == null, 'unexpected Chat audio');
      continue;
    }
    if (audio == null) {
      requireValue(!utterance, 'missing requested Chat audio');
      continue;
    }
    requireValue(!identities.has(audio.id), 'duplicate Chat audio id');
    identities.add(audio.id);
    requireValue(modes.includes('text') || content === null, 'unexpected Chat audio-only text');
    audioTranscript(audio.transcript);
    if (modes.includes('text') || utterance)
      requireValue(audio.transcript === utterance, 'Chat audio transcript mismatch');
  }
  if (result.usage?.q4t_audio_synthesis || result.usage?.completion_tokens_details?.audio_tokens)
    requireValue(identities.size, 'audio usage without spoken output');
}

function validateModerationReceipt(request, result) {
  if (request.moderation == null) return;
  requireValue(object(request.moderation) && result.moderation != null, 'missing requested moderation receipt');
  const policy = request.moderation.policy;
  if (policy == null) return;
  requireValue(object(policy), 'invalid moderation policy');
  for (const direction of ['input', 'output']) {
    const rule = policy[direction];
    if (rule == null) continue;
    requireValue(object(rule) && ['score', 'block'].includes(rule.mode), 'invalid moderation rule');
    if (rule.mode !== 'block') continue;
    const report = result.moderation[direction];
    requireValue(report.type === 'moderation_results', 'missing blocking decision');
    if (report.results[0].flagged) {
      const choices = result.choices ?? [result];
      requireValue(choices.every(c => c.finish_reason === 'content_filter' && c.logprobs == null &&
        Object.entries(c.message).every(([k, v]) => k === 'role' || v == null || v === '')),
      'output survived moderation block');
      // An input block prevents the output classifier from running.
      return direction;
    }
  }
}

function checkChatMode(request, requireInput) {
  const prompt = Object.hasOwn(request, 'prompt'), messages = Object.hasOwn(request, 'messages');
  requireValue(!(prompt && messages) && (prompt || messages || !requireInput),
    'provide exactly one of prompt or messages');
  if (messages) requireValue(Array.isArray(request.messages) && request.messages.length, 'messages are required');
  toolPolicy(request);
}

function checkRawControls(request, tools) {
  const has = k => Object.hasOwn(request, k);
  if (has('prompt')) {
    text(request.prompt, 'invalid Chat prompt', true);
    requireValue(!['tools', 'verbosity', 'enable_thinking', 'preserve_thinking',
      'reasoning_effort', 'add_vision_id', 'chat_template_kwargs'].some(has),
    'Chat template options require messages');
  }
  requireValue(!['tool_choice', 'parallel_tool_calls', 'reasoning_field', 'include_reasoning'].some(has) &&
    ['functions', 'function_call', 'thinking_token_budget'].every(k => request[k] == null),
  'Chat controls require parsed messages');
  const fmt = request.response_format;
  requireValue(fmt == null || (object(fmt) && Object.keys(fmt).length === 1 && fmt.type === 'text'),
    'output constraints require parsed messages');
  // Non-strict functions can be part of the input template even in raw mode.
  requireValue(tools.every(t => t.type === 'function' && t.function.strict !== true),
    'constrained tools require parsed messages');
}

export function validateOutputReceipts(request, result) {
  const inputBlocked = validateModerationReceipt(request, result) === 'input';
  validateAudioReceipt(request, result);
  validateLogprobsReceipt(request, result);
  validateStructuredReceipt(request, result);
  const { include_reasoning: include = true, reasoning_field: field } = request;
  const names = ['reasoning', 'reasoning_content'];
  requireValue(typeof include === 'boolean' && (field === undefined || names.includes(field)),
    'invalid reasoning controls');
  for (const { message, finish_reason: finish } of result.choices ?? [result]) {
    for (const name of names) {
      if (message[name] != null) requireValue(include && (field === undefined || field === name),
        'unexpected Chat reasoning field');
    }
  }
  // A stream can omit usage. Input moderation can finish before generation,
  // whereas output filtering retains the actual generation counts.
  const counts = result.usage;
  if (counts == null) return;
  if (inputBlocked) requireValue(counts.total_tokens === 0, 'generation usage after input block');
  const limit = inputBlocked ? null : request.thinking_token_budget ?? null;
  const actual = counts.q4t_thinking_budget?.limit ?? null;
  requireValue(limit instanceof ExactJsonNumber ? actual !== null &&
    decimalIdentity(limit.lexeme) === decimalIdentity(String(actual)) : actual === limit,
    'Chat thinking budget differs from request');
  const prediction = !inputBlocked && request.prediction != null;
  requireValue(Object.hasOwn(counts.completion_tokens_details ?? {}, 'accepted_prediction_tokens') === prediction,
    'Chat prediction usage differs from request');
}

function choiceResults(id, model, values, counts, metadata, { requireUsage = true, preserveToolArguments = false } = {}) {
  requireValue(typeof preserveToolArguments === 'boolean', 'preserveToolArguments must be boolean');
  const extra = moderationMetadata(metadata);
  extra.created = metadata.created;
  if (Object.hasOwn(metadata, 'service_tier')) extra.service_tier = metadata.service_tier;
  if (Object.hasOwn(metadata, 'metadata')) {
    const labels = metadata.metadata;
    if (labels !== null) {
      requireValue(object(labels) && Object.keys(labels).length <= 16, 'invalid Chat metadata');
      for (const [key, value] of Object.entries(labels)) {
        text(key, 'invalid metadata key'); text(value, 'invalid metadata value');
        requireValue([...key].length <= 64 && [...value].length <= 512, 'Chat metadata limit');
      }
    }
    extra.metadata = clone(labels);
  }
  requireValue(values.length >= 1 && values.length <= 128, 'invalid choice count');
  requireValue(values.every(value => object(value) && integer(value.index)), 'invalid choice index');
  values.sort((a, b) => a.index - b.index);
  for (const [index, value] of values.entries()) requireValue(value.index === index, 'missing or duplicate choice index');
  const checked = counts === null && !requireUsage ? null : usage(counts, values.length);
  const choices = values.map(value => {
    const result = completion(id, model, value.message, value.finish_reason, checked, preserveToolArguments);
    return { index: value.index, message: result.message, finish_reason: result.finish_reason,
      logprobs: logprobs(value.logprobs) };
  });
  if (choices.length === 1) {
    const { message, finish_reason, logprobs } = choices[0];
    return { id, model, message, finish_reason, usage: checked,
      ...(logprobs !== null ? { logprobs } : {}), ...extra };
  }
  return { id, model, choices, usage: checked, ...extra };
}

function completion(id, model, msg, finish, checkedUsage, preserveToolArguments) {
  text(id, 'missing completion ID', true); text(model, 'missing model', true);
  requireValue(['stop', 'length', 'tool_calls', 'function_call', 'content_filter'].includes(finish), 'unsupported finish reason');
  const rawArguments = finish === 'length' ||
    (preserveToolArguments && ['tool_calls', 'function_call'].includes(finish));
  const result = message(msg, rawArguments ? argumentText : argumentsObject);
  const calls = result.tool_calls ?? [];
  requireValue(result.refusal == null || (!calls.length && result.function_call == null),
    'refusal cannot authorize tool execution');
  if (finish !== 'length') {
    requireValue((finish === 'tool_calls') === (calls.length > 0), 'finish/tool batch mismatch');
    requireValue((finish === 'function_call') === (result.function_call != null), 'finish/function mismatch');
  }
  return { id, model, message: result, finish_reason: finish, usage: checkedUsage };
}

function diagnosticEnvelope(value) {
  if (!object(value) || !Object.hasOwn(value, 'error')) return false;
  fields(value, ['error']);
  fields(value.error, ['message', 'type', 'code', 'param']);
  text(value.error.message, 'missing error message'); text(value.error.type, 'missing error type', true);
  text(value.error.code, 'missing error code', true);
  if (value.error.param !== null) text(value.error.param, 'invalid error param');
  return true;
}

function envelope(value, kind) {
  requireValue(object(value), 'response must be an object');
  if (diagnosticEnvelope(value)) throw new RemoteError(value.error);
  requireValue(value.object === kind && Number.isSafeInteger(value.created) && Array.isArray(value.choices), 'invalid response envelope');
  requireValue(Object.hasOwn(value, 'q4t_moderation_usage') === (value.moderation != null) &&
    (value.moderation == null || value.q4t_moderation_usage != null), 'incomplete moderation receipt');
  requireValue(value.service_tier == null || ['auto', 'default', 'flex', 'scale', 'priority', 'fast'].includes(value.service_tier),
    'invalid response service_tier');
  text(value.id, 'missing response ID', true); text(value.model, 'missing response model', true);
}

// Only Chat integer positions have a signed 32-bit exponent on the wire.
// Check before Number discards the original exponent of a zero coefficient.
const counts = (...keys) => Object.fromEntries(keys.map(key => [key, true]));
const alternativeScore = { bytes: [true], logprob: tokenScore };
const scoredTokens = [{ ...alternativeScore, top_logprobs: [alternativeScore] }];
const chatScores = { content: scoredTokens, refusal: scoredTokens };
const messageNumbers = { audio: { expires_at: true },
  annotations: [{ url_citation: counts('start_index', 'end_index') }] };
const chatNumbers = {
  created: true,
  q4t_moderation_usage: counts('input_tokens', 'output_tokens', 'model_steps'),
  usage: {
    ...counts('prompt_tokens', 'completion_tokens', 'total_tokens'),
    prompt_tokens_details: counts('cached_tokens', 'audio_tokens', 'text_tokens', 'image_tokens', 'cache_write_tokens'),
    completion_tokens_details: counts('reasoning_tokens', 'audio_tokens', 'text_tokens',
      'accepted_prediction_tokens', 'rejected_prediction_tokens'),
    q4t_thinking_budget: counts('limit', 'consumed', 'forced_closure_tokens'),
    q4t_audio_preparation: counts('input_tokens', 'output_tokens', 'audio_tokens'),
    q4t_audio_synthesis: counts('input_tokens', 'output_tokens'),
  },
  choices: [{ index: true, message: messageNumbers, delta: { ...messageNumbers, tool_calls: [{ index: true }] },
    logprobs: chatScores }],
};

export function parseJsonWire(raw, { preserveToolArguments = false } = {}) {
  requireValue(raw.length <= MAX_RESPONSE_BYTES, 'response byte limit');
  const event = readJsonValue(new TextDecoder('utf-8', { fatal: true }).decode(raw), false, 65536, null, chatNumbers);
  return { result: parseCompletion(event, { preserveToolArguments }), events: [event] };
}

/** Validate a decoded Chat completion. Sorting must never change the caller's choices. */
export function parseCompletion(event, { preserveToolArguments = false } = {}) {
  envelope(event, 'chat.completion');
  const choices = clone(event.choices, MAX_REQUEST_VALUES, false, chatNumbers.choices);
  return choiceResults(event.id, event.model, choices, event.usage, event, { preserveToolArguments });
}

export function parseSseWire(raw, { requireUsage = true, preserveToolArguments = false } = {}) {
  return readStream(raw, requireUsage, preserveToolArguments, false);
}

function readStream(raw, requireUsage, preserveToolArguments, prefix) {
  requireValue(typeof requireUsage === 'boolean', 'requireUsage must be boolean');
  requireValue(raw.length <= MAX_RESPONSE_BYTES, 'response byte limit');
  // Keep the leading BOM until its original bytes have been counted.
  const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true });
  let source;
  try {
    source = decoder.decode(raw, { stream: prefix });
  } catch (error) {
    if (!prefix || !(error instanceof TypeError)) throw error;
    throw new ProtocolError('invalid received SSE UTF-8');
  }
  requireValue(prefix || source.endsWith('\r') || source.endsWith('\n'), 'incomplete SSE line');
  let data = [], eventBytes = 0, done = false, diagnostic = false, identity, counts = null;
  const states = new Map(), events = [];
  let metadata = {}, serviceTier;
  const finished = () => states.size > 0 && [...states.values()].every(state => state.finish !== null);
  function feed(event) {
    envelope(event, 'chat.completion.chunk');
    const current = [event.id, event.model, event.created];
    identity ??= current;
    requireValue(sameChatField(current, identity), 'response identity changed');
    if (Object.hasOwn(event, 'service_tier')) {
      requireValue(serviceTier == null || event.service_tier == null || serviceTier === event.service_tier,
        'response service_tier changed mid-stream');
      serviceTier ??= event.service_tier;
    }
    if (!prefix) events.push(event);
    if (event.choices.length === 0 && event.moderation != null) {
      requireValue(finished() && counts === null && metadata.moderation === undefined, 'unexpected moderation terminal');
      metadata = moderationMetadata(event);
      if (event.usage == null) return;
    }
    if (event.choices.length === 0) {
      requireValue(finished() && counts === null, 'unexpected usage terminal');
      counts = usage(event.usage, states.size); return;
    }
    requireValue(metadata.moderation == null && event.moderation == null, 'choice during or after moderation terminal');
    requireValue(event.choices.length >= 1 && event.choices.length <= 128 && counts === null && event.usage == null,
      'choice after usage or mixed usage');
    const indices = new Set();
    for (const choice of event.choices) {
    requireValue(object(choice) && integer(choice.index) && choice.index < 128 &&
      !indices.has(choice.index), 'invalid choice index');
    indices.add(choice.index);
    if (!states.has(choice.index)) states.set(choice.index,
      { role: false, finish: null, content: '', refusal: null, reasoning: '', reasoningField: undefined, calls: [], functionCall: null, logprobs: null, annotations: null });
    const state = states.get(choice.index);
    requireValue(state.finish === null, 'choice after terminal');
    let { role, finish, content, reasoning, reasoningField, calls } = state;
    const delta = choice.delta;
    const probabilities = logprobs(choice.logprobs);
    if (probabilities !== null) {
      state.logprobs ??= { content: null, refusal: null };
      for (const key of ['content', 'refusal']) if (probabilities[key] !== null) {
        state.logprobs[key] ??= [];
        state.logprobs[key].push(...probabilities[key]);
      }
    }
    fields(delta, ['role', 'content', 'refusal', 'reasoning', 'reasoning_content', 'tool_calls', 'function_call', 'annotations', 'audio']);
    requireValue(Object.hasOwn(choice, 'finish_reason') || audioExpiryOnly(delta),
      'missing finish_reason outside audio expiry');
    if (Object.hasOwn(delta, 'role')) { requireValue(!role && delta.role === 'assistant', 'invalid role delta'); role = true; }
    requireValue(role, 'delta before role');
    if (delta.audio != null) appendAudioDelta(state, delta.audio);
    if (delta.refusal != null) {
      state.refusal ??= '';
      state.refusal += text(delta.refusal, 'invalid refusal');
    }
    if (delta.content != null) content += text(delta.content, 'invalid content delta');
    if (delta.annotations != null) {
      requireValue(Array.isArray(delta.annotations), 'invalid annotation delta');
      state.annotations ??= [];
      requireValue(state.annotations.length + delta.annotations.length <= MAX_GENERATED_CITATIONS, 'annotation capacity exceeded');
      state.annotations.push(...clone(delta.annotations));
    }
    for (const key of ['reasoning', 'reasoning_content']) if (delta[key] != null) {
      requireValue(!reasoningField || reasoningField === key, 'reasoning field changed');
      reasoningField = key; reasoning += text(delta[key], 'invalid reasoning delta');
    }
    requireValue(delta.tool_calls === undefined || Array.isArray(delta.tool_calls), 'invalid tool delta list');
    for (const tool of delta.tool_calls ?? []) {
      requireValue(state.functionCall === null, 'mixed call dialects');
      requireValue(object(tool) && integer(tool.index) && tool.index <= calls.length, 'invalid tool index');
      if (tool.index === calls.length) {
        requireValue(calls.length < MAX_TOOL_CALLS && ['function', 'custom'].includes(tool.type), 'invalid tool type/count');
        const id = toolId(tool.id), kind = tool.type;
        requireValue(!calls.some(c => c.id === id), 'duplicate tool ID');
        text(tool[kind]?.name, 'missing initial tool name', true);
        calls.push({ id, type: kind, [kind]: { name: '', [kind === 'custom' ? 'input' : 'arguments']: '' } });
      }
      const call = calls[tool.index], kind = call.type, key = kind === 'custom' ? 'input' : 'arguments';
      fields(tool, ['index', 'id', 'type', kind]);
      // A continuation may omit its identity, but cannot clear it.
      requireValue((!Object.hasOwn(tool, 'id') || tool.id === call.id) &&
        (!Object.hasOwn(tool, 'type') || tool.type === kind), 'tool identity changed');
      if (!Object.hasOwn(tool, kind)) continue;
      const part = tool[kind];
      fields(part, ['name', key]);
      if (Object.hasOwn(part, 'name')) {
        const suffix = text(part.name, 'invalid tool delta');
        if (suffix && call[kind][key]) (state.extended ??= []).push([kind, call[kind].name]);
        call[kind].name = toolName(call[kind].name + suffix, kind);
      }
      if (Object.hasOwn(part, key)) call[kind][key] += text(part[key], 'invalid tool delta');
    }
    if (delta.function_call != null) {
      requireValue(!calls.length, 'mixed call dialects');
      fields(delta.function_call, ['name', 'arguments']);
      state.functionCall ??= { name: '', arguments: '' };
      if (delta.function_call.name && state.functionCall.arguments && state.functionCall.name)
        (state.extended ??= []).push(['function', state.functionCall.name]);
      for (const key of ['name', 'arguments']) if (Object.hasOwn(delta.function_call, key))
        state.functionCall[key] += text(delta.function_call[key], 'invalid legacy function delta');
      if (state.functionCall.name) toolName(state.functionCall.name, 'legacy');
    }
    if (choice.finish_reason != null) {
      requireValue(['stop', 'length', 'tool_calls', 'function_call', 'content_filter'].includes(choice.finish_reason), 'unsupported finish reason');
      finish = choice.finish_reason;
    }
    Object.assign(state, { role, finish, content, reasoning, reasoningField });
    }
  }
  let start = 0;
  for (const ending of source.matchAll(/\r\n|[\r\n]/g)) {
    let line = source.slice(start, ending.index);
    eventBytes += Buffer.byteLength(line) + ending[0].length;
    requireValue(eventBytes <= MAX_EVENT_BYTES, 'SSE event byte limit');
    if (start === 0 && line.startsWith('\uFEFF')) line = line.slice(1);
    start = ending.index + ending[0].length;
    if (!line) {
      if (data.length) {
        requireValue(!done, 'SSE data after DONE');
        const payload = data.join('\n');
        if (payload === '[DONE]') {
          if (!diagnostic) {
            requireValue(finished(), 'DONE before finish');
            requireValue(!requireUsage || counts !== null, 'DONE before requested usage');
          }
          done = true;
        } else {
          requireValue(!diagnostic, 'SSE event after Chat error');
          const event = readJsonValue(payload, false, 65536, null, chatNumbers);
          if (prefix && diagnosticEnvelope(event)) diagnostic = true;
          else feed(event);
        }
      }
      data = []; eventBytes = 0;
    } else if (line.startsWith(':')) { /* heartbeat */
    } else if (line.startsWith('data:')) {
      const value = line.slice(5); data.push(value.startsWith(' ') ? value.slice(1) : value);
    } else throw new ProtocolError('unsupported SSE field');
  }
  if (prefix) {
    // Only a blank line commits an SSE event, even when a UTF-8 character was cut.
    const tail = raw.length - Buffer.byteLength(source.slice(0, start));
    requireValue(eventBytes + tail <= MAX_EVENT_BYTES && (!(done || diagnostic) || (!data.length && !tail)),
      'invalid received SSE tail');
    // An error's optional DONE says nothing about unfinished choices.
    return { identity, states, counts, metadata, serviceTier, done: done && !diagnostic };
  }
  requireValue(done && !data.length && identity && finished(), 'incomplete SSE terminal');
  const choices = [...states.entries()].map(([index, state]) => {
    return { index, message: streamMessage(state), finish_reason: state.finish, logprobs: state.logprobs };
  });
  metadata.created = identity[2];
  if (serviceTier !== undefined) metadata.service_tier = serviceTier;
  const result = choiceResults(identity[0], identity[1], choices, counts, metadata,
    { requireUsage, preserveToolArguments });
  for (const [index, part] of states) {
    if (part.extended) extendedNames.set((result.choices?.[index] ?? result).message, part.extended);
  }
  return { result, events };
}

function streamMessage(state) {
  const { calls, content, reasoning, reasoningField } = state;
  requireValue(state.role, 'choice missing role');
  const nullable = calls.length || state.functionCall || state.refusal !== null || state.audio;
  const msg = { role: 'assistant', content: nullable && !content ? null : content };
  if (state.audio) {
    const { id, expires_at, transcript, data } = state.audio;
    requireValue(transcript.length > 0, 'missing audio transcript');
    msg.audio = { id, expires_at, transcript: transcript.join(''), data: data.join('') };
  }
  if (state.refusal !== null) msg.refusal = state.refusal;
  if (state.annotations !== null) msg.annotations = state.annotations;
  if (reasoningField !== undefined) msg[reasoningField] = reasoning;
  if (calls.length) msg.tool_calls = calls;
  if (state.functionCall) msg.function_call = state.functionCall;
  return msg;
}

function receivedStream(raw, request, expectedId) {
  if (raw === undefined) return;
  requireValue(raw instanceof Uint8Array && raw.length > 0 && request.stream === true,
    'expected captured Chat SSE bytes');
  const state = readStream(raw, request.stream_options?.include_usage === true, false, true);
  const { states, identity, counts, done, metadata } = state;
  requireValue(states.size && identity[1] === request.model &&
    (expectedId === undefined || identity[0] === expectedId), 'received Chat identity mismatch');
  const count = request.n ?? 1;
  requireValue(integer(count) && Math.max(...states.keys()) < count && count <= 128 &&
    (!(counts || done || metadata.moderation) || states.size === count), 'received Chat choice mismatch');
  if ([...states.values()].some(part => part.extended)) {
    const { declared } = toolDeclarations(request);
    for (const part of states.values()) checkStreamNames(part.extended, declared);
  }
  return state;
}

function sameChatField(actual, saved) {
  // Wire numbers already passed exact checks. A replay may spell zero
  // with the opposite sign, including timestamps, token bytes and counts.
  return isDeepStrictEqual(actual, saved) || sameJsonValue(actual, saved, () => {});
}

function checkReceivedStream(state, result) {
  if (!state) return;
  const mismatch = 'stored Chat conflicts with received stream';
  const starts = (value, prefix) =>
    requireValue(typeof value === 'string' && value.startsWith(prefix), mismatch);
  const items = (value, prefix) => requireValue(Array.isArray(value) &&
    sameChatField(value.slice(0, prefix.length), prefix), mismatch);
  function checkCall(actual, seen) {
    const key = Object.hasOwn(seen, 'input') ? 'input' : 'arguments';
    starts(actual?.[key], seen[key]);
    if (seen[key]) requireValue(actual.name === seen.name, mismatch);
    else starts(actual.name, seen.name);
  }
  requireValue(sameChatField(state.identity, [result.id, result.model, result.created]), mismatch);
  for (const [key, value] of Object.entries({ service_tier: state.serviceTier,
    usage: state.counts, ...state.metadata })) {
    requireValue(value == null || sameChatField(value, result[key]), mismatch);
  }
  const choices = result.choices ?? [result];
  for (const [index, part] of state.states) {
    const choice = choices[index], msg = choice.message;
    if (part.finish !== null) {
      const finished = streamMessage(part);
      // Filtered GETs use null where the stream has no content delta.
      if (part.finish === 'content_filter' && finished.content === '' && msg.content === null) finished.content = null;
      requireValue(part.finish === choice.finish_reason && sameChatField(finished, msg) &&
        sameChatField(part.logprobs, choice.logprobs ?? null), mismatch);
      continue;
    }
    if (part.content) starts(msg.content, part.content);
    if (part.reasoningField !== undefined) starts(msg[part.reasoningField], part.reasoning);
    if (part.refusal !== null) starts(msg.refusal, part.refusal);
    if (part.annotations) items(msg.annotations, part.annotations);
    for (const [key, values] of Object.entries(part.logprobs ?? {})) {
      if (values !== null) items(choice.logprobs?.[key], values);
    }
    for (const [key, value] of Object.entries(part.audio ?? {})) {
      if (Array.isArray(value)) starts(msg.audio?.[key], value.join(''));
      else requireValue(msg.audio?.[key] === value, mismatch);
    }
    if (part.functionCall) checkCall(msg.function_call, part.functionCall);
    for (const [pos, call] of part.calls.entries()) {
      const other = msg.tool_calls?.[pos], kind = call.type;
      requireValue(other?.id === call.id && other.type === kind, mismatch);
      checkCall(other[kind], call[kind]);
    }
  }
  // A GET or replay may assemble the same name using different fragments.
  // Keep both sets of boundaries for the eventual execution registry.
  for (const [index, part] of state.states) {
    if (!part.extended) continue;
    const msg = choices[index].message;
    extendedNames.set(msg, [...(extendedNames.get(msg) ?? []), ...part.extended]);
  }
}

export function prepareToolCalls(result, validators, customValidators = {}) {
  for (const [kind, name] of extendedNames.get(result.message) ?? []) {
    requireValue(!Object.hasOwn(kind === 'custom' ? customValidators : validators, name),
      'registered tool name changed after input began');
  }
  return invocationCalls(toolTurnMessage(result, argumentsObject)).map(call => {
    if (call.type === 'custom') {
      const { name, input } = call.custom;
      requireValue(Object.hasOwn(customValidators, name) && typeof customValidators[name] === 'function', 'unregistered custom tool');
      requireValue(customValidators[name](input) === undefined, 'validator must return undefined or throw');
      return { call_id: call.id, type: 'custom', name, input };
    }
    const name = call.function.name, args = argumentsObject(call.function.arguments);
    requireValue(Object.hasOwn(validators, name) && typeof validators[name] === 'function', 'unregistered tool');
    requireValue(validators[name](clone(args)) === undefined, 'validator must return undefined or throw');
    return { call_id: call.id, name, arguments: args };
  });
}

function invocationCalls(msg) {
  return msg.function_call == null ? (msg.tool_calls ?? []) :
    [{ id: msg.function_call.name, type: 'function', function: msg.function_call }];
}

function assistantReference(msg) {
  // Older moderation and Evals readers stop at a null alias. Keep conflicts visible.
  if (typeof msg.reasoning === 'string' && msg.reasoning_content === null) delete msg.reasoning_content;
  else if (typeof msg.reasoning_content === 'string' && msg.reasoning === null) delete msg.reasoning;
  if (msg.tool_calls === null ||
      (object(msg.function_call) && Array.isArray(msg.tool_calls) && msg.tool_calls.length === 0)) {
    delete msg.tool_calls;
  }
  if (msg.audio != null) msg.audio = { id: msg.audio.id };
  return msg;
}

// Keep original field presence until the saved request has been compared.
function checkSavedHistory(history, storedInput = false) {
  for (const msg of history) {
    if (msg?.annotations != null) {
      requireValue(msg.role === 'assistant', 'citations require an assistant');
      annotations(msg.annotations, msg.content, MAX_HISTORY_CITATIONS);
    }
    if (msg?.role !== 'assistant') continue;
    const { audio } = msg;
    if (audio != null) {
      if (object(audio) && Object.keys(audio).length === 1 && Object.hasOwn(audio, 'id'))
        audioIdentity('id', audio.id);
      else {
        requireValue(!storedInput, 'invalid stored audio reference');
        audioMessage(audio);
      }
    }
  }
}

function projectSavedHistory(history) {
  checkSavedHistory(history);
  return projectAssistants(history);
}

function projectAssistants(history) {
  for (const msg of history) if (msg?.role === 'assistant') assistantReference(msg);
  return history;
}

function historyMessage(value, checkArguments = argumentsObject) {
  return assistantReference(message(value, checkArguments));
}

function toolTurnMessage(result, checkArguments) {
  const msg = historyMessage(result.message, checkArguments);
  const legacy = msg.function_call != null;
  requireValue(msg.refusal == null && (legacy || msg.tool_calls?.length) &&
    result.finish_reason === (legacy ? 'function_call' : 'tool_calls'), 'not a completed tool turn');
  return msg;
}

function cacheBreakpoint(part) {
  if (!Object.hasOwn(part, 'prompt_cache_breakpoint')) return;
  const marker = part.prompt_cache_breakpoint;
  fields(marker, ['mode', 'ttl']);
  // Only text parts can omit the type in the native cache planner.
  requireValue((Object.hasOwn(part, 'type') || Object.hasOwn(part, 'text')) &&
    marker.mode === 'explicit' && (!Object.hasOwn(marker, 'ttl') || ['30m', '12h'].includes(marker.ttl)),
  'invalid cache breakpoint');
}

function toolResultContent(value, legacy, nativeTextParts) {
  if (legacy && value === null) return null;
  if (legacy || typeof value === 'string') return text(value, 'expected a text tool result');
  requireValue(Array.isArray(value) && value.length > 0 && value.length <= MAX_REQUEST_VALUES &&
    Object.keys(value).length === value.length, 'expected nonempty tool text parts');
  // Snapshot each index once. Retain its original object only to distinguish
  // an omitted type from a non-enumerable one that JSON would drop.
  const source = Array.from({length: value.length}, (_, index) => value[index]);
  const parts = clone(source);
  for (const [index, part] of parts.entries()) {
    fields(part, ['type', 'text', 'prompt_cache_breakpoint']);
    requireValue(Object.hasOwn(part, 'text') &&
      (Object.hasOwn(part, 'type') ? part.type === 'text' :
        nativeTextParts && !Object.hasOwn(source[index], 'type')),
    'expected a text part in tool result');
    text(part.text, 'invalid tool result text');
    cacheBreakpoint(part);
  }
  return parts;
}

export function appendToolResults(history, result, results, options = {}) {
  return appendToolMessages(history, result, results, argumentsObject, options);
}

export function appendToolErrors(history, result, errors, options = {}) {
  return appendToolMessages(history, result, errors, argumentText, options);
}

function appendToolMessages(history, result, results, checkArguments, options) {
  fields(options, ['nativeTextParts']);
  const nativeTextParts = Object.hasOwn(options, 'nativeTextParts') ? options.nativeTextParts : false;
  requireValue(typeof nativeTextParts === 'boolean', 'expected a boolean nativeTextParts');
  const msg = toolTurnMessage(result, checkArguments), calls = invocationCalls(msg);
  requireValue(object(results) && calls.length === Object.keys(results).length &&
    calls.every(c => Object.hasOwn(results, c.id)), 'provide exactly one result per tool ID');
  return [...projectSavedHistory(clone(history)), msg, ...calls.map(c => ({
    ...(msg.function_call != null ? { role: 'function', name: c.id } :
      { role: 'tool', tool_call_id: c.id }),
    content: toolResultContent(results[c.id], msg.function_call != null, nativeTextParts) }))];
}

export function appendFinal(history, result) {
  requireValue(result.finish_reason === 'stop' && !result.message.tool_calls?.length &&
    !result.message.function_call, 'not a final response');
  return [...projectSavedHistory(clone(history)), historyMessage(result.message)];
}

export const SCHEMA_INSTRUCTION = 'Return exactly one JSON object matching the following JSON Schema. ' +
  'Use its descriptions to interpret the fields and enum values. Do not include markdown fences.\n';

export function withJsonSchema(body, schema, { name = 'answer' } = {}) {
  requireValue(object(body) && !Object.hasOwn(body, 'response_format'), 'response_format already set or invalid request');
  requireValue(object(schema) && (schema.type === 'object' || typeof schema.$ref === 'string'), 'an object JSON Schema is required');
  requireValue(typeof name === 'string' && /^[A-Za-z0-9_-]{1,64}$/.test(name), 'invalid schema name');
  let encoded, checked;
  try {
    encoded = stringifyJson(schema);
    requireValue(Buffer.byteLength(encoded) <= 2 * 1024 * 1024, 'schema exceeds 2 MiB');
    checked = parseJson(encoded, { exactNumbers: true });
  } catch (error) { throw new ProtocolError('invalid JSON schema: ' + error.message); }
  requireValue(body.tools == null || (Array.isArray(body.tools) && body.tools.length <= 128),
    'tools must be an array with at most 128 declarations');
  for (const tool of body.tools ?? [])
    requireValue(object(tool) && ['function', 'custom'].includes(tool.type) &&
      object(tool[tool.type]) && typeof tool[tool.type].name === 'string' && tool[tool.type].name.length,
    'invalid tool definition');
  requireValue(body.parse_response !== false, 'schema requires parsed messages');
  requireValue(Array.isArray(body.messages) && body.messages.length && body.messages.every(object) &&
    body.messages.some(m => ['system', 'developer', 'user', 'assistant'].includes(m.role)),
  'schema requires a valid message history');
  const result = clone(body);
  const user = projectSavedHistory(result.messages).findLast(m => m.role === 'user');
  const instruction = SCHEMA_INSTRUCTION + encoded;
  if (!user) result.messages.unshift({ role: 'system', content: instruction });
  else if (typeof user.content === 'string') user.content += '\n\n' + instruction;
  else {
    requireValue(Array.isArray(user.content), 'invalid user content');
    user.content.push({ type: 'text', text: instruction });
  }
  result.response_format = { type: 'json_schema', json_schema: { name, strict: true, schema: checked } };
  return result;
}

function requestCredentials(input, required = false) {
  requireValue(object(input), 'invalid cancellation credentials');
  const id = Object.hasOwn(input, 'request_id'), token = Object.hasOwn(input, 'cancel_token');
  if (!required && !id && !token) return null;
  const { request_id, cancel_token } = input;
  requireValue(id && token && typeof request_id === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(request_id) &&
    !/^(?:chatcmpl|cmpl)-auto-/.test(request_id) &&
    typeof cancel_token === 'string' && /^[0-9a-f]{64}$/.test(cancel_token),
  'invalid cancellation credentials');
  return { request_id, cancel_token };
}

function checkRequestOptions(request) {
  const credentials = requestCredentials(request);
  if (Object.hasOwn(request, 'request_timeout_ms')) {
    const value = request.request_timeout_ms;
    const exact = value instanceof ExactJsonNumber;
    const number = exact ? Number(value.lexeme) : value;
    requireValue(integer(number) && number >= 1 && number <= MAX_REQUEST_TIMEOUT_MS &&
      (!exact || decimalIdentity(value.lexeme) === decimalIdentity(String(number))),
    'invalid request deadline');
  }
  checkStreamOptions(request);
  return credentials;
}

function checkStreamOptions({ stream, stream_options: options }) {
  requireValue(stream == null || typeof stream === 'boolean', 'invalid stream flag');
  if (options == null) return;
  requireValue(stream === true, 'stream_options requires stream=true');
  fields(options, ['include_usage', 'include_obfuscation']);
  requireValue(Object.values(options).every(v => typeof v === 'boolean'), 'invalid stream options');
}

function storedImage(image, frame = false) {
  const result = typeof image === 'string' ? { url: image } : image;
  fields(result, ['url', 'detail']);
  const details = frame ? ['auto'] : ['auto', 'low', 'high', 'original'];
  requireValue(result.detail === undefined || details.includes(result.detail), 'invalid stored image detail');
  const url = text(result?.url, 'invalid stored image URL', true);
  // ParseImageInputSource accepts remote images. DecodeMediaUrl accepts
  // inline frames only. Neither check should make the client fetch a URL.
  if (url.startsWith('http://') || url.startsWith('https://')) {
    const authority = /^https?:\/\/([^/?#]+)/.exec(url);
    requireValue(!frame && Buffer.byteLength(url) <= 8192 && authority &&
      !authority[1].includes('@') && !/[\x00-\x20\x7f\\]/.test(url), 'invalid stored remote image');
    return result;
  }
  if (url.startsWith('data:')) {
    const header = /^data:image\/(png|jpeg|gif|webp);base64,/.exec(url);
    requireValue(header && (!frame || header[1] !== 'webp') && header[0].length < url.length,
      'invalid stored image data URI');
    storedBase64(url.slice(header[0].length));
    return result;
  }
  storedBase64(url);
  for (const [prefix, mime] of [['iVBORw0KGgo', 'png'], ['/9j/', 'jpeg'], ['R0lGOD', 'gif'], ['UklGR', 'webp']]) {
    if (url.startsWith(prefix)) {
      requireValue(!frame || mime !== 'webp', 'invalid stored video frame format');
      return { ...result, url: 'data:image/' + mime + ';base64,' + url };
    }
  }
  return result;
}

function storedBase64(data) {
  // Check unused bits without decoding a second copy of the attachment.
  requireValue(data.length % 4 === 0 && /^[A-Za-z0-9+/]*={0,2}$/.test(data), 'invalid stored media base64');
  if (data.endsWith('==')) requireValue('AQgw'.includes(data.at(-3)), 'invalid stored media padding');
  else if (data.endsWith('=')) requireValue('AEIMQUYcgkosw048'.includes(data.at(-2)), 'invalid stored media padding');
  return data.length / 4 * 3 - (data.endsWith('==') ? 2 : data.endsWith('=') ? 1 : 0);
}

// Decode only aligned Base64 quanta covering the requested header.
function mediaHeader(data, offset, count) {
  const start = Math.floor(offset / 3) * 4, end = Math.ceil((offset + count) / 3) * 4;
  const bytes = Buffer.from(data.slice(start, end), 'base64');
  return bytes.subarray(offset % 3, offset % 3 + count);
}

// Mirror audio_detail::Detect and WaveTag.
function matchesAudioContainer(data, size, format) {
  if (size < 12) return false;
  let header = mediaHeader(data, 0, 12);
  if (format === 'mp3') {
    // ID3 may precede AAC or FLAC too. Only read the framing bytes.
    let tags = 0, offset = 0;
    while (header.toString('latin1', 0, 3) === 'ID3') {
      const version = header[3], flags = header[5];
      if (++tags > 4096 || version < 2 || version > 4 || header[4] === 255 ||
          (flags & (0xff >> version))) return false;
      let length = 0;
      for (const byte of header.subarray(6, 10)) {
        if (byte & 0x80) return false;
        length = (length << 7) | byte;
      }
      offset += 10 + length;
      if (version === 4 && (flags & 0x10)) {
        if (offset + 10 > size) return false;
        const footer = mediaHeader(data, offset, 10);
        if (footer.toString('latin1', 0, 3) !== '3DI' ||
            !footer.subarray(3).equals(header.subarray(3, 10))) return false;
        offset += 10;
      }
      if (offset + 12 > size) return false;
      header = mediaHeader(data, offset, 12);
    }
    return header.toString('latin1', 4, 8) !== 'ftyp' &&
      header[0] === 0xff && (header[1] & 0xe0) === 0xe0 &&
      (header[1] & 0xf6) !== 0xf0 && (header[1] & 0x06) !== 0;
  }
  if (header.toString('latin1', 0, 4) !== 'RIFF' || header.toString('latin1', 8) !== 'WAVE' ||
    header.readUInt32LE(4) !== size - 8) return false;
  let offset = 12, chunks = 0, tag = 0, samples = false;
  while (offset < size) {
    if (++chunks > 4096 || size - offset < 8) return false;
    const chunk = mediaHeader(data, offset, 8), type = chunk.toString('latin1', 0, 4);
    const length = chunk.readUInt32LE(4), padded = length + (length & 1);
    offset += 8;
    if (padded > size - offset) return false;
    if (type === 'fmt ') {
      if (tag || length < 16) return false;
      const info = mediaHeader(data, offset, Math.min(length, 40));
      tag = info.readUInt16LE(0);
      if (tag === 0xfffe) {
        if (length < 40 || info.readUInt16LE(16) < 22 ||
          info.toString('hex', 26, 40) !== '000000001000800000aa00389b71') return false;
        tag = info.readUInt16LE(24);
      }
    } else if (type === 'data') {
      if (samples || !length) return false;
      samples = true;
    }
    offset += padded;
  }
  return samples && tag !== 0;
}

// Match file_video_container.h when a PDF name or MIME conflicts with video.
function quickTimeFile(data, size, prefix) {
  if (size < 8) return false;
  if (prefix.toString('latin1', 4, 8) === 'ftyp') {
    const at = prefix.readUInt32BE(0) === 1 ? 16 : 8;
    return size >= at + 4 && !['avif', 'avis', 'heic', 'heix', 'hevc', 'hevx', 'mif1', 'msf1']
      .includes(prefix.toString('latin1', at, at + 4));
  }
  let movie = false, media = false, offset = 0;
  for (let i = 0; i < 65536 && size - offset >= 8; ++i) {
    const head = mediaHeader(data, offset, 16), type = head.toString('latin1', 4, 8);
    let length = head.readUInt32BE(0);
    const header = length === 1 ? 16 : 8;
    if (head.length < header) return false;
    if (length === 1) length = Number(head.readBigUInt64BE(8));
    else if (length === 0) length = size - offset;
    if (length < header || length > size - offset || type === 'ftyp') return false;
    movie ||= type === 'moov' && length >= header + 8;
    media ||= type === 'mdat' && length > header;
    offset += length;
    if (offset === size) return movie && media;
  }
  return false;
}

function storedFile(value) {
  fields(value, ['file_data', 'file_id', 'filename']);
  const byId = Object.hasOwn(value, 'file_id');
  requireValue(byId !== Object.hasOwn(value, 'file_data'), 'expected one stored file source');
  if (Object.hasOwn(value, 'filename')) {
    const name = text(value.filename, 'invalid stored filename', true);
    requireValue(Buffer.byteLength(name) <= 1024 && !/[\x00-\x1f\x7f]/.test(name), 'invalid stored filename');
  }
  if (byId) {
    requireValue(typeof value.file_id === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(value.file_id),
      'invalid stored file ID');
    return;
  }
  let data = text(value.file_data, 'invalid stored file data', true), mime = '';
  if (data.startsWith('data:')) {
    const comma = data.indexOf(',');
    requireValue(comma >= 0 && comma <= 320, 'invalid stored file URI');
    const header = /^([a-z0-9+.-]+\/[a-z0-9+.-]+)(?:;charset=utf-8)?;base64$/i.exec(data.slice(5, comma));
    requireValue(header && header[1].length <= 255, 'invalid stored file media type');
    mime = header[1].toLowerCase();
    data = data.slice(comma + 1);
  }
  const size = storedBase64(data);
  requireValue(size > 0, 'empty PDF');
  const prefix = mediaHeader(data, 0, 20);
  if (prefix.toString('latin1', 0, 5) === '%PDF-') return;
  const name = (value.filename ?? '').toLowerCase();
  const magic = prefix.toString('hex');
  requireValue((mime === 'application/pdf' || name.endsWith('.pdf')) &&
    !mime.startsWith('video/') && !/\.(mp4|m4v|mov|webm|mkv)$/.test(name) &&
    !['504b0304', '504b0506', '7b5c727466', 'd0cf11e0a1b11ae1', '1a45dfa3'].some(v => magic.startsWith(v)) &&
    !quickTimeFile(data, size, prefix), 'Chat file input requires a PDF');
}

// Reverse PublicStoredMessage only after checking its public projection.
function storedContent(row) {
  const parts = row.content_parts, source = row.original_content_parts ?? parts;
  delete row.content_parts;
  delete row.original_content_parts;
  if (source === null) {
    requireValue(typeof row.content === 'string' ||
      (row.content === null && ['assistant', 'function'].includes(row.role)), 'missing stored content');
    return { audioParts: 0, visualItems: 0, fileSources: 0 };
  }
  requireValue(Array.isArray(source) && source.length, 'invalid stored parts');
  const projected = [], texts = [], refusals = [];
  let audioParts = 0, visualItems = 0, fileSources = 0;
  for (const part of source) {
    requireValue(object(part), 'invalid stored content part');
    cacheBreakpoint(part);
    if (part.type === 'refusal') {
      fields(part, ['type', 'refusal']);
      requireValue(row.role === 'assistant', 'invalid stored refusal role');
      refusals.push(text(part.refusal, 'invalid stored refusal'));
    } else if (Object.hasOwn(part, 'text')) {
      fields(part, ['type', 'text', 'prompt_cache_breakpoint']);
      requireValue(part.type === undefined || part.type === 'text', 'invalid stored text part');
      texts.push(text(part.text, 'invalid stored text'));
      projected.push({ ...part, type: 'text' });
    } else {
      requireValue(row.role === 'user', 'media requires a user message');
      // One source video consumes one item even after frame projection.
      if (Object.hasOwn(part, 'video_frames') || Object.hasOwn(part, 'image_url')) visualItems++;
      if (part.type === 'file' || part.type === 'image_url') fileSources++;
      if (Object.hasOwn(part, 'video_frames')) {
        fields(part, ['type', 'video_frames', 'video_timestamps', 'detail', 'prompt_cache_breakpoint']);
        requireValue((part.type === undefined || part.type === 'video_frames') &&
          (part.detail === undefined || ['auto', 'low', 'high'].includes(part.detail)) &&
          Array.isArray(part.video_frames) && part.video_frames.length >= 2 && part.video_frames.length <= 32,
        'invalid stored frames');
        const times = part.video_timestamps;
        if (times !== undefined) {
          requireValue(Array.isArray(times) && times.length === part.video_frames.length, 'invalid frame count');
          let previous = -1;
          for (const t of times) {
            // Check the source bound before comparing adjacent binary64 times.
            const exact = decimal(t), seconds = Number(t);
            requireValue(exact.sign >= 0 && compare(exact, decimal(86400)) <= 0 &&
              (seconds !== 0 || exact.sign === 0) && seconds > previous, 'invalid stored frame timestamp');
            previous = seconds;
          }
        }
        for (const frame of part.video_frames) projected.push({ type: 'image_url', image_url: storedImage(frame, true) });
        if (Object.hasOwn(part, 'prompt_cache_breakpoint'))
          projected.at(-1).prompt_cache_breakpoint = part.prompt_cache_breakpoint;
      } else if (Object.hasOwn(part, 'image_url')) {
        fields(part, ['type', 'image_url', 'prompt_cache_breakpoint']);
        requireValue(part.type === undefined || part.type === 'image_url', 'invalid stored image part');
        projected.push({ ...part, type: 'image_url', image_url: storedImage(part.image_url) });
      } else {
        requireValue(['file', 'input_audio'].includes(part.type) && object(part[part.type]), 'invalid stored media');
        fields(part, ['type', part.type, 'prompt_cache_breakpoint']);
        if (part.type === 'file') storedFile(part.file);
        else {
          fields(part.input_audio, ['format', 'data']);
          requireValue(['wav', 'mp3'].includes(part.input_audio.format), 'invalid stored audio format');
          const data = text(part.input_audio.data, 'missing stored audio data', true);
          requireValue(matchesAudioContainer(data, storedBase64(data), part.input_audio.format),
            'stored audio container and format differ');
          audioParts++;
        }
        projected.push(part);
      }
    }
  }
  requireValue(isDeepStrictEqual(parts, projected.length ? projected : null) &&
    row.content === (texts.length ? texts.join('') : null), 'stored content projection mismatch');
  if (refusals.length) {
    text(row.refusal, 'missing stored refusal');
    // Retain an independent explanation but avoid repeating synthesized text.
    if (row.refusal === refusals.join('')) delete row.refusal;
  }
  row.content = source;
  return { audioParts, visualItems, fileSources };
}

function storedCallId(call) {
  requireValue(object(call), 'invalid stored tool call');
  const identified = Object.hasOwn(call, 'id');
  if (call.type === 'custom') {
    fields(call, ['type', 'custom', 'id']);
    fields(call.custom, ['name', 'input']);
    toolName(call.custom.name, 'custom');
    text(call.custom.input, 'invalid stored custom input');
    return toolId(call.id);
  }
  requireValue(call.type === 'function' || (!identified && call.type === undefined), 'invalid stored call type');
  const nested = Object.hasOwn(call, 'function');
  requireValue(!identified || nested, 'invalid stored function shape');
  fields(call, nested ? ['id', 'type', 'function'] : ['type', 'name', 'arguments']);
  const fn = nested ? call.function : call;
  if (nested) fields(fn, ['name', 'arguments']);
  toolName(fn.name, 'function');
  if (!object(fn.arguments) || numeric(fn.arguments)) {
    // Previously rejected API arguments are data, never an execution plan.
    if (identified) argumentText(fn.arguments);
    else argumentsObject(fn.arguments);
  }
  return identified ? toolId(call.id) : null;
}

function checkStoredTurns(messages) {
  let pending = null, legacy = null;
  for (const msg of messages) {
    if (legacy !== null) {
      requireValue(msg.role === 'function' && msg.name === legacy, 'missing or mismatched legacy result');
      pending = new Set(); legacy = null;
      continue;
    }
    if (msg.role === 'tool') {
      if (pending === null) requireValue(!Object.hasOwn(msg, 'tool_call_id'), 'orphan stored result');
      else requireValue(pending.delete(toolId(msg.tool_call_id)), 'unexpected stored tool result');
      continue;
    }
    requireValue(!pending?.size && msg.role !== 'function', 'incomplete stored tool batch');
    pending = null;
    if (msg.role !== 'assistant') continue;
    const calls = msg.tool_calls, fn = msg.function_call;
    requireValue(calls == null || (Array.isArray(calls) && calls.length <= MAX_TOOL_CALLS), 'invalid stored call list');
    if (fn != null) {
      requireValue(!calls?.length, 'mixed stored tool dialects');
      fields(fn, ['name', 'arguments']);
      legacy = toolName(fn.name, 'legacy');
      argumentText(fn.arguments);
    } else if (calls?.length) {
      const ids = new Set(calls.map(storedCallId));
      if (!ids.has(null) || ids.size !== 1) {
        requireValue(!ids.has(null) && ids.size === calls.length, 'mixed or repeated stored IDs');
        pending = ids;
      }
    }
  }
  requireValue(!pending?.size && legacy === null, 'missing stored tool results');
}

function checkStoredId(completionId) {
  requireValue(typeof completionId === 'string' && completionId.length >= 1 && completionId.length <= 128 &&
    !/[^A-Za-z0-9_-]/.test(completionId), 'invalid stored completion ID');
}

function checkCreationReceipt(request, key, caps, completionId) {
  requireValue(request.store === true && !Object.hasOwn(request, 'q4t_replay_only'),
    'expected the original stored Chat request');
  requireValue(typeof key === 'string' && key.length >= 1 && key.length <= 255 &&
    !/[^!-~]|,/.test(key), 'invalid Chat creation key');
  const receipt = caps.application_state?.stored_chat_creation_receipt;
  requireValue(receipt?.header === 'Idempotency-Key' && receipt.requires_store === true &&
    receipt.claim_before_preparation === true && receipt.lookup_field === 'q4t_replay_only' &&
    receipt.lookup_value === true && receipt.replay === 'stored_completion' &&
    receipt.stream === 'reconstructed_deltas' && receipt.missing_receipt === 'stored_write_outcome_unknown',
  'stored Chat creation receipt unavailable');
  if (completionId !== undefined) {
    checkStoredId(completionId);
    requireValue(!Object.hasOwn(request, 'request_id') || completionId === request.request_id,
      'stored Chat request ID mismatch');
  }
}

function checkHistoryCount(count) {
  requireValue(count === undefined || (integer(count) && count >= 1 && count <= 4096),
    'invalid expected message count');
}

function checkHistoryOptions(pageSize, expectedCount, shrinkOnPressure) {
  checkHistoryCount(expectedCount);
  requireValue(integer(pageSize) && pageSize >= 1 && pageSize <= 100, 'invalid page size');
  requireValue(typeof shrinkOnPressure === 'boolean', 'shrinkOnPressure must be boolean');
}

// Operate on the request snapshot before any asynchronous transport callback.
function storedTurnInputs(request, count, expectedHistoryId) {
  requireValue(object(request), 'expected the original stored Chat request');
  let source;
  if (Object.hasOwn(request, 'prompt')) {
    requireValue(!Object.hasOwn(request, 'messages') && typeof request.prompt === 'string',
      'invalid stored Chat prompt');
    source = [{ role: 'user', content: request.prompt }];
  } else if (Object.hasOwn(request, 'messages')) source = request.messages;
  else {
    // A detail read after replacement cannot prove the original identity.
    requireValue(expectedHistoryId != null, 'stored Chat needs original input or history ID');
    return undefined;
  }
  requireValue(Array.isArray(source) && source.length && source.length <= 4096 &&
    (count === undefined || count === source.length), 'invalid stored Chat input count');
  for (const msg of source) {
    requireValue(object(msg) && !numeric(msg), 'invalid stored Chat input');
    if (msg.name == null) delete msg.name;
    // Storage writes null for permitted omissions. Check presence before
    // projecting, while a missing legacy result is distinguishable.
    if (!Object.hasOwn(msg, 'content')) {
      requireValue(msg.role === 'assistant' && (
        (Array.isArray(msg.tool_calls) && msg.tool_calls.length > 0) ||
        object(msg.function_call) || typeof msg.refusal === 'string' || object(msg.audio)),
      'missing stored Chat input content');
      msg.content = null;
    }
    requireValue(msg.content !== null || msg.role === 'assistant' || msg.role === 'function',
      'unexpected null stored Chat input content');
    if (msg.role === 'assistant' && Array.isArray(msg.content)) {
      const parts = msg.content.filter(v => v?.type === 'refusal' && typeof v.refusal === 'string');
      // PublicStoredMessage synthesizes this field from refusal parts.
      if (parts.length && (msg.refusal == null || msg.refusal === parts.map(v => v.refusal).join('')))
        delete msg.refusal;
    }
  }
  checkSavedHistory(source, true);
  return source;
}

function checkHistoryId(value) {
  requireValue(typeof value === 'string' && /^[0-9a-f]{32}$/.test(value),
    'missing or invalid stored Chat history ID');
  return value;
}

class StoredMessages {
  constructor(completionId, expectedCount, expectedHistoryId) {
    if (expectedHistoryId !== undefined) this.expectedHistoryId = checkHistoryId(expectedHistoryId);
    checkStoredId(completionId);
    checkHistoryCount(expectedCount);
    this.completionId = completionId;
    this.expected = expectedCount;
    this.messages = [];
    this.audioParts = 0;
    this.visualItems = 0;
    this.fileSources = 0;
    this.more = true;
  }

  bindPage(headers, requireHistoryId) {
    // Headers joins duplicate fields with commas. Only one nonce is valid.
    const current = headers['x-q4t-chat-history'];
    if (current !== undefined || requireHistoryId || this.expectedHistoryId !== undefined) checkHistoryId(current);
    if (this.expectedHistoryId !== undefined || this.after !== undefined) {
      requireValue(current === (this.expectedHistoryId ?? this.historyId), 'stored Chat history changed');
    }
    this.historyId = current;
  }

  reducedLimit(limit, error) {
    const available = this.expected === undefined ? limit :
      Math.min(limit, this.expected - this.messages.length);
    if (available <= 1 || error?.status !== 503 || error.capture?.length !== 1) return;
    const [{ status, headers, transport_eof: complete, raw }] = error.capture;
    if (!complete || status !== 503 || raw.length >= 65536 || !completeBodyLength(headers, raw.length)) return;
    const media = headers['content-type'] ?? '';
    if (media.includes(',') || media.split(';')[0].trim().toLowerCase() !== 'application/json' ||
        ['content-range', 'retry-after', 'retry-after-ms'].some(key => Object.hasOwn(headers, key)) ||
        (headers['x-should-retry'] ?? 'true').trim().toLowerCase() !== 'true') return;
    // SDK error parsing can collapse duplicate JSON keys. Inspect the same
    // complete bytes that produced the exception before changing the query.
    try {
      const json = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(raw);
      if (parseJson(json)?.error?.code !== 'chat_page_memory_exhausted') return;
    } catch {
      return;
    }
    // Across all pages there can be at most five reductions from 100.
    return Math.min(16, Math.floor(available / 2));
  }

  add(page, limit = 100) {
    fields(page, ['object', 'data', 'first_id', 'last_id', 'has_more']);
    requireValue(this.more && page.object === 'list' && typeof page.has_more === 'boolean',
      'invalid stored Chat page');
    const rows = page.data, max = this.expected ?? 4096;
    requireValue(Array.isArray(rows) && rows.length && rows.length <= limit &&
      this.messages.length + rows.length <= max && page.first_id === rows[0]?.id &&
      page.last_id === rows.at(-1)?.id, 'inconsistent stored Chat page');
    for (const row of rows) {
      const id = createHash('sha256').update(this.completionId + ':' + this.messages.length).digest('hex');
      requireValue(row?.id === 'chatmsg_' + id, 'wrong stored Chat completion or position');
      fields(row, ['id', 'role', 'name', 'content', 'content_parts', 'original_content_parts',
        'audio', 'refusal', 'annotations', 'reasoning', 'reasoning_content',
        'tool_calls', 'function_call', 'tool_call_id']);
      requireValue(['system', 'developer', 'user', 'assistant', 'tool', 'function'].includes(row.role) &&
        Object.hasOwn(row, 'content') && Object.hasOwn(row, 'content_parts') &&
        row.original_content_parts !== null && (row.role === 'tool' || !Object.hasOwn(row, 'tool_call_id')) &&
        (row.role === 'assistant' || !['tool_calls', 'function_call', 'refusal', 'reasoning', 'reasoning_content']
          .some(key => Object.hasOwn(row, key))), 'invalid stored message role or parts');
      const msg = clone(row);
      delete msg.id;
      if (msg.name == null) delete msg.name;
      else requireValue(Buffer.byteLength(text(msg.name, 'invalid stored name')) <= 4096,
        'stored name exceeds byte limit');
      for (const key of ['reasoning', 'reasoning_content', 'refusal']) {
        if (msg[key] != null) text(msg[key], 'invalid stored assistant text');
      }
      requireValue(msg.reasoning == null || msg.reasoning_content == null ||
        msg.reasoning === msg.reasoning_content, 'conflicting stored reasoning');
      if (msg.audio != null) {
        fields(msg.audio, ['id']);
        requireValue(msg.role === 'assistant' && Object.hasOwn(msg.audio, 'id'), 'invalid stored audio reference');
      }
      if (msg.role === 'function') requireValue(msg.content_parts === null &&
        !['original_content_parts', 'audio', 'annotations'].some(key => Object.hasOwn(msg, key)),
      'invalid stored legacy result');
      const { audioParts, visualItems, fileSources } = storedContent(msg);
      this.audioParts += audioParts;
      this.visualItems += visualItems;
      this.fileSources += fileSources;
      requireValue(this.fileSources <= 32, 'too many stored file sources');
      requireValue(this.audioParts <= 8, 'too many stored audio parts');
      requireValue(this.visualItems <= 8, 'too many stored visual items');
      checkSavedHistory([msg], true);
      this.messages.push(msg);
    }
    this.more = page.has_more;
    this.after = page.last_id;
    requireValue(!this.more || this.messages.length < max, 'unexpected next page');
  }

  finish(inputs) {
    requireValue(!this.more && (this.expected === undefined || this.messages.length === this.expected),
      'incomplete stored Chat history');
    checkStoredTurns(this.messages);
    // Both trees are bounded. Projecting first would erase nulls and empty legacy call lists.
    requireValue(!inputs || sameJsonValue(inputs, this.messages, () => {}), 'stored Chat input mismatch');
    return projectAssistants(this.messages);
  }
}

// Input pages in ascending order. The generated reply is a separate resource.
export function restoreStoredMessages(completionId, pages, { expectedCount } = {}) {
  const history = new StoredMessages(completionId, expectedCount);
  let remaining = 32 * 1024 * 1024;
  for (const page of pages) {
    const snapshot = clone(page);
    remaining -= Buffer.byteLength(JSON.stringify(snapshot));
    requireValue(remaining >= 0, 'stored Chat history exceeds byte limit');
    history.add(snapshot);
  }
  return history.finish();
}

export function makeRequest(messages, options = {}, { jsonSchema, schemaName = 'answer' } = {}) {
  requireValue(Array.isArray(messages) && messages.length, 'messages are required');
  requireValue(!(Object.hasOwn(options, 'max_tokens') && Object.hasOwn(options, 'max_completion_tokens')),
    'provide only one output token limit');
  const request = { model: 'qwen3.8-flash-next', messages: clone(messages), parse_response: true,
    stream: true, stream_options: { include_usage: true }, enable_thinking: false,
    max_completion_tokens: 256, request_timeout_ms: 120000,
    request_id: 'js-' + randomBytes(16).toString('hex'), cancel_token: randomBytes(32).toString('hex'), ...clone(options) };
  if (Array.isArray(request.messages)) projectSavedHistory(request.messages);
  if (Object.hasOwn(options, 'max_tokens')) delete request.max_completion_tokens;
  const budget = request.max_tokens ?? request.max_completion_tokens;
  requireValue(Number.isInteger(budget) && budget >= 1 && budget <= 2147483647, 'invalid output budget');
  if (request.stream !== true && !Object.hasOwn(options, 'stream_options')) delete request.stream_options;
  checkRequestOptions(request);
  checkChatMode(request, true);
  return jsonSchema === undefined ? request : withJsonSchema(request, jsonSchema, { name: schemaName });
}

function checkModelId(name) {
  text(name, 'invalid model identifier', true);
  requireValue(Buffer.byteLength(name) <= 256 && !/[\x00-\x20\x7f]/.test(name), 'invalid model identifier');
}

export function validateCapabilities(value, model, protocolSha256, templateSha256) {
  requireValue(value?.object === 'q4t.capabilities' && value.schema_version === 1, 'incompatible capabilities');
  const aliases = Object.hasOwn(value, 'model_aliases') ? value.model_aliases : [];
  requireValue(Array.isArray(aliases) && aliases.length <= 32, 'invalid model aliases');
  checkModelId(value.model);
  const names = new Set([value.model]);
  for (const alias of aliases) {
    checkModelId(alias);
    requireValue(!names.has(alias), 'duplicate model alias');
    names.add(alias);
  }
  requireValue(names.has(model), 'capability model mismatch');
  for (const key of ['messages', 'reasoning_content', 'tool_calls', 'stream', 'stream_include_usage']) requireValue(value.chat?.[key] === true, 'missing chat capability ' + key);
  const tools = value.tools;
  requireValue(tools?.type === 'function' && tools.execution === 'client' &&
    Array.isArray(tools.tool_choice) && tools.tool_choice.every(choice => typeof choice === 'string') &&
    tools.tool_choice.includes('auto') && Array.isArray(tools.parallel_tool_calls) &&
    tools.parallel_tool_calls.every(flag => typeof flag === 'boolean') &&
    tools.parallel_tool_calls.includes(true), 'incompatible tools');
  const profile = value.template?.message_profile;
  requireValue(['qwen3.8-native-v2', 'qwen3.8-openai-v3', 'qwen3.8-openai-v4'].includes(profile),
    'incompatible message profile');
  if (profile === 'qwen3.8-openai-v4') {
    const refusal = value.chat.refusal_output;
    requireValue(refusal?.profile === 'q4t-refusal-v1' && refusal.chat_json === true &&
      refusal.chat_sse === true, 'incompatible refusal capability');
  }
  for (const hash of [value.protocol_source_sha256, ...['reference_sha256', 'renderer_source_sha256',
    'tool_history_source_sha256', 'fixture_sha256'].map(k => value.template[k])])
    requireValue(typeof hash === 'string' && hash.length === 64 && /^[0-9a-f]{64}$/.test(hash), 'invalid capability identity');
  requireValue(protocolSha256 === undefined || value.protocol_source_sha256 === protocolSha256, 'protocol identity mismatch');
  requireValue(templateSha256 === undefined || value.template.reference_sha256 === templateSha256, 'template identity mismatch');
  return clone(value);
}

function sdkStreamEventMatches(wire, decoded) {
  // The expiry-only audio choice omits finish_reason on the wire. SDK 7.47
  // fills missing reasons with null; SDK 6.34 retains the original choice.
  const choices = wire.choices.map((choice, index) => {
    if (!Object.hasOwn(choice, 'finish_reason') &&
        decoded?.choices?.[index]?.finish_reason === null &&
        audioExpiryOnly(choice.delta))
      return { ...choice, finish_reason: null };
    return choice;
  });
  return isDeepStrictEqual({ ...wire, choices }, decoded);
}

async function untilAborted(signal, operation) {
  signal.throwIfAborted();
  let onAbort;
  const interrupted = new Promise(resolve => { onAbort = resolve; });
  signal.addEventListener('abort', onAbort, { once: true });
  try {
    const value = await Promise.race([operation(), interrupted]);
    signal.throwIfAborted();
    return value;
  } finally {
    signal.removeEventListener('abort', onAbort);
  }
}

async function writeCapture(sink, bytes, signal) {
  // A sink may retain, transfer or modify its buffer after it returns.
  const copy = Buffer.alloc(bytes.length);
  bytes.copy(copy);
  try {
    await untilAborted(signal, () => sink(copy));
  } catch (cause) {
    signal.throwIfAborted();
    throw new Error('response capture sink failed', { cause });
  }
}

function checkAudioPreflight(plan, parts) {
  fields(plan, ['object', 'profile', 'status', 'model', 'protocol_source_sha256', 'requested_model',
    'input', 'output', 'audio', 'checks', 'execution_guaranteed']);
  requireValue(plan.status === 'requires_audio_preparation', 'invalid audio preflight status');
  const { input, output, audio, checks } = plan;
  fields(input, ['tokens', 'mode', 'capacity']);
  requireValue(input.tokens === null && input.mode === 'context_upper_bound' &&
    integer(input.capacity) && input.capacity > 0, 'invalid pre-transcription input bound');
  fields(audio, ['parts', 'transcribed']);
  requireValue(parts >= 1 && parts <= 8 && audio.parts === parts && audio.transcribed === false,
    'preflight audio parts mismatch');
  fields(output, ['reserved_tokens', 'auxiliary_tokens', 'preparation_tokens']);
  requireValue(integer(output.reserved_tokens) && output.reserved_tokens > 0 &&
    integer(output.preparation_tokens) && output.preparation_tokens > 0 &&
    integer(output.auxiliary_tokens), 'invalid pre-transcription output bound');
  const checked = ['input', 'file_inputs', 'container_headers'];
  const pending = ['audio_decoded', 'media', 'web_search', 'template', 'tokenizer',
    'budget', 'request_registered', 'gpu_executed'];
  fields(checks, [...checked, ...pending]);
  requireValue(checked.every(key => checks[key] === true) && pending.every(key => checks[key] === false),
    'invalid audio preflight checks');
}

function preflightSeed(value) {
  if (value === null) return null;
  requireValue(value instanceof ExactJsonNumber || Number.isSafeInteger(value), 'invalid preflight sampling seed');
  const [digits, exponent = '0'] = decimalIdentity(String(value)).split('e');
  const zeros = BigInt(exponent);
  requireValue(zeros >= 0n && BigInt(digits.replace('-', '').length) + zeros <= 19n, 'invalid preflight sampling seed');
  const seed = BigInt(digits) * 10n ** zeros;
  requireValue(seed >= -(1n << 63n) && seed < (1n << 63n), 'invalid preflight sampling seed');
  return seed;
}

function checkPreflight(plan, request, includePrompt, includeTokenIds, pin) {
  requireValue(object(plan) && plan.profile === 'q4t-preflight-v1' && plan.execution_guaranteed === false,
    'invalid preflight profile or execution guarantee');
  const deferred = plan.object === 'q4t.preflight';
  requireValue(deferred || plan.object === 'q4t.chat.preflight', 'invalid preflight object');
  const parts = Array.isArray(request.messages) ? request.messages.reduce((n, m) =>
    n + (m?.role === 'user' && Array.isArray(m.content)
      ? m.content.filter(part => part?.type === 'input_audio').length : 0), 0) : 0;
  requireValue(deferred === (parts > 0), 'preflight input mode mismatch');
  if (deferred) checkAudioPreflight(plan, parts);
  const identified = Object.hasOwn(plan, 'model');
  requireValue((identified || deferred) && identified === Object.hasOwn(plan, 'protocol_source_sha256') &&
    (identified || !Object.hasOwn(plan, 'requested_model')), 'incomplete preflight identity');
  if (identified) {
    text(plan.model, 'missing preflight model', true);
    requireValue(typeof plan.protocol_source_sha256 === 'string' &&
      /^[a-f0-9]{64}$/.test(plan.protocol_source_sha256) && plan.protocol_source_sha256.length === 64,
      'invalid preflight protocol identity');
    if (Object.hasOwn(plan, 'requested_model'))
      requireValue(typeof plan.requested_model === 'string' && plan.requested_model !== plan.model &&
        plan.requested_model === request.model, 'preflight alias mismatch');
    if (Object.hasOwn(request, 'model'))
      requireValue((plan.requested_model ?? plan.model) === request.model, 'preflight model mismatch');
  }
  requireValue(pin === undefined || plan.protocol_source_sha256 === pin, 'preflight protocol identity mismatch');
  if (deferred) return;
  if (plan.sampling !== undefined) {
    requireValue(object(plan.sampling), 'invalid preflight sampling');
    const seed = preflightSeed(plan.sampling.seed);
    if (Object.hasOwn(request, 'seed'))
      requireValue(seed === preflightSeed(request.seed), 'preflight sampling seed mismatch');
  }
  requireValue(integer(plan.prompt_tokens) && plan.prompt_tokens > 0, 'invalid preflight token count');
  requireValue(Object.hasOwn(plan, 'prompt') === includePrompt && Object.hasOwn(plan, 'token_ids') === includeTokenIds,
    'preflight preview selection mismatch');
  for (const [section, keys] of Object.entries({ checks: ['gpu_executed', 'request_registered'],
    admission: ['slot_reserved', 'availability_checked'], file_preparation: ['snapshots_persisted'],
    moderation: ['scores_executed'] })) {
    if (Object.hasOwn(plan, section)) requireValue(object(plan[section]) &&
      keys.every(key => plan[section][key] === false), 'invalid read-only preflight ' + section);
  }
  if (plan.file_preparation) requireValue(plan.file_preparation.model_steps === 0, 'file preflight executed model');
  if (includePrompt) {
    text(plan.prompt, 'invalid preflight prompt', true);
    if (Object.hasOwn(plan, 'prompt_bytes')) requireValue(Buffer.byteLength(plan.prompt) === plan.prompt_bytes,
      'preflight prompt byte count mismatch');
  }
  if (includeTokenIds) requireValue(Array.isArray(plan.token_ids) && plan.token_ids.length === plan.prompt_tokens &&
    plan.token_ids.every(integer), 'invalid preflight token IDs');
}

// Some SDKs add OPENAI_CUSTOM_HEADERS even when the caller constructs a
// new client for every transaction. Inspect the actual SDK configuration.
function writeSDK(sdk) {
  const defaults = sdk._options?.defaultHeaders;
  if (!defaults) return sdk;
  const names = Object.keys(defaults);
  if (defaults.values instanceof Headers && defaults.nulls instanceof Set) {
    names.push(...defaults.values.keys(), ...defaults.nulls);
  } else if (defaults instanceof Headers || defaults instanceof Map || Array.isArray(defaults)) {
    names.push(...Array.from(defaults, pair => pair[0]));
  } else {
    requireValue(!defaults[Symbol.iterator], 'Cannot verify default operation headers');
  }
  requireValue(names.every(name => typeof name === 'string' &&
    !['idempotency-key', 'x-stainless-retry-count'].includes(name.toLowerCase())),
    'Remove default operation headers before writing');
  return sdk;
}

export class ChatClient {
  #apiKey;
  #historyHeaders;
  constructor(OpenAI, { baseURL = 'http://127.0.0.1:8080/v1', model = 'qwen3.8-flash-next',
    protocolSha256, templateSha256, timeoutMs = 120000, apiKey, caFile, connectHost, fetchImpl } = {}) {
    const url = new URL(baseURL);
    const rawPath = /^https?:\/\/[^/?#]+(\/[^?#]*)?$/.exec(baseURL)?.[1];
    requireValue(['http:', 'https:'].includes(url.protocol) && !url.username && !url.password &&
      !url.search && !url.hash && rawPath === url.pathname && url.pathname.length <= 516 &&
      /^(?:\/[A-Za-z0-9._~-]+)*\/v1\/?$/.test(url.pathname) &&
      url.pathname.split('/').every(part => part !== '.' && part !== '..'),
    'expected explicit /v1 base URL with an optional canonical path prefix');
    requireValue(integer(timeoutMs) && timeoutMs > 0 &&
      timeoutMs <= MAX_REQUEST_TIMEOUT_MS + NETWORK_GRACE_MS, 'invalid total deadline');
    requireValue(apiKey === undefined || typeof apiKey === 'string' && /^[!-~]{1,4096}$/.test(apiKey), 'invalid API key');
    requireValue(fetchImpl === undefined || typeof fetchImpl === 'function' && caFile === undefined &&
      connectHost === undefined, 'custom Fetch cannot silently override CA or connection IP');
    this.OpenAI = OpenAI; this.baseURL = url.href.replace(/\/$/, ''); this.model = model;
    this.protocolSha256 = protocolSha256; this.templateSha256 = templateSha256;
    this.timeoutMs = timeoutMs;
    this.#apiKey = apiKey ?? 'q4t-local-no-auth';
    this.fetchImpl = fetchImpl ?? nodeFetch(this.baseURL, { caFile, connectHost });
  }

  #historyReader() {
    // The Fetch adapter protects the origin. Keep the same prefix, transport
    // and SDK settings across the detail, all pages and any reduced GET.
    const reader = new ChatClient(this.OpenAI, {
      baseURL:this.baseURL, apiKey:this.#apiKey, model:this.model, timeoutMs:this.timeoutMs,
      protocolSha256:this.protocolSha256, templateSha256:this.templateSha256, fetchImpl:this.fetchImpl,
    });
    reader.#historyHeaders = null;
    return reader;
  }

  async transaction(action, { signal, sink } = {}, maxResponseBytes = MAX_RESPONSE_BYTES,
    expectedType, expectedStatus = 200) {
    requireValue(integer(maxResponseBytes) && maxResponseBytes > 0 && maxResponseBytes <= MAX_RESPONSE_BYTES,
      'invalid response byte limit');
    const controller = new AbortController(), records = [];
    const stop = (reason = new Error('transaction deadline exceeded')) => {
      controller.abort(reason);
      for (const r of records) r.reader?.cancel(controller.signal.reason).catch(() => {});
    };
    const timer = setTimeout(stop, this.timeoutMs);
    const abort = () => stop(new Error('transaction aborted', { cause: signal.reason }));
    signal?.addEventListener('abort', abort, { once: true });
    if (signal?.aborted) abort();
    const captureFetch = async (url, init) => {
      controller.signal.throwIfAborted();
      requireValue(records.length === 0, 'automatic retry or multiple requests forbidden');
      if (this.#historyHeaders !== undefined) {
        // A fresh SDK instance can pick up new environment defaults. Compare
        // the effective headers before forwarding a later request to Fetch.
        const current = [...new Headers(init.headers)];
        if (this.#historyHeaders === null) this.#historyHeaders = current;
        else if (!isDeepStrictEqual(current, this.#historyHeaders)) {
          const error = new ProtocolError('stored Chat request headers changed');
          stop(error);
          throw error;
        }
      }
      const record = { chunks: [], bytes: 0, complete: false }; records.push(record);
      const response = await this.fetchImpl(url, { ...init, redirect: 'error', signal: AbortSignal.any([controller.signal, ...(init.signal ? [init.signal] : [])]) });
      if (controller.signal.aborted) {
        // An injected transport can still hand over a body after cancellation.
        response.body?.cancel(controller.signal.reason).catch(() => {});
        controller.signal.throwIfAborted();
      }
      record.status = response.status; record.headers = Object.fromEntries(response.headers);
      requireValue(response.body, 'missing response body');
      // Enforce the limit before either consumer can read ahead of the other.
      const bounded = response.body.pipeThrough(new TransformStream({
        transform(value, stream) {
          record.bytes += value.byteLength;
          if (record.bytes > maxResponseBytes) {
            const error = new ProtocolError('response byte limit');
            stop(error);
            throw error;
          }
          stream.enqueue(value);
        },
      }), { signal: controller.signal });
      const [sdkBody, capture] = bounded.tee(); record.reader = capture.getReader();
      record.finished = (async () => {
        try {
          while (true) {
            const { done, value } = await record.reader.read();
            requireValue(!controller.signal.aborted, 'response aborted before complete EOF');
            if (done) { record.complete = true; break; }
            const bytes = Buffer.from(value); record.chunks.push(bytes);
            if (sink) await writeCapture(sink, bytes, controller.signal);
          }
        } catch (error) { controller.abort(error); throw error; }
        finally { record.reader.releaseLock(); record.reader = null; }
      })();
      record.finished.catch(() => {});
      return new Response(sdkBody, { status: response.status, statusText: response.statusText, headers: response.headers });
    };
    try {
      controller.signal.throwIfAborted();
      const sdk = new this.OpenAI({ baseURL: this.baseURL, apiKey: this.#apiKey,
        maxRetries: 0, timeout: this.timeoutMs, fetch: captureFetch });
      const value = await untilAborted(controller.signal, () => action(sdk, controller.signal));
      requireValue(records.length === 1, 'request was not captured');
      await records[0].finished;
      controller.signal.throwIfAborted();
      const record = records[0];
      requireValue(record.complete, 'incomplete response');
      requireValue(completeBodyLength(record.headers, record.bytes), 'inconsistent Chat response length');
      // SDK success includes other 2xx statuses. Only a complete response of
      // the requested kind may authorize a tool plan or a discovery result.
      if (expectedType !== undefined) {
        requireValue(record.status === expectedStatus, 'unexpected HTTP success status');
        // Fetch folds repeated Content-Type fields into a comma-separated value.
        const type = record.headers['content-type'] ?? '';
        requireValue(!Object.hasOwn(record.headers, 'content-range'), 'partial response');
        requireValue(!type.includes(',') && type.split(';')[0].trim().toLowerCase() === expectedType,
          'unexpected response content type');
      }
      return { value, raw: Buffer.concat(record.chunks), status: record.status, headers: record.headers };
    } catch (caught) {
      const reason = controller.signal.aborted ? controller.signal.reason : caught;
      const error = reason instanceof Error ? reason : new Error('Chat transaction failed', { cause: reason });
      stop(error);
      await Promise.allSettled(records.map(r => r.finished));
      error.capture = records.map(r => ({ raw: Buffer.concat(r.chunks), status: r.status,
        headers: r.headers, transport_eof: r.complete, automatic_retry: false }));
      throw error;
    } finally {
      clearTimeout(timer); signal?.removeEventListener('abort', abort);
    }
  }

  // The initial POST may have streamed. Retrieval always returns one final JSON.
  async storedCompletion(completionId, input, options = {}) {
    return this.#storedCompletion(completionId, clone(input), options);
  }

  async #storedCompletion(completionId, request,
    { signal, preserveToolArguments = false, receivedSse, expectedHistoryId }) {
    checkStoredId(completionId);
    requireValue(typeof preserveToolArguments === 'boolean', 'preserveToolArguments must be boolean');
    requireValue(object(request) && request.store === true && request.model === this.model &&
      (!Object.hasOwn(request, 'request_id') || request.request_id === completionId),
    'expected the original stored Chat request');
    checkChatMode(request, false);
    const received = receivedStream(receivedSse, request, completionId);
    const query = expectedHistoryId === undefined ? undefined :
      { q4t_history_id: checkHistoryId(expectedHistoryId) };
    const response = await this.transaction((sdk, abort) =>
      sdk.chat.completions.retrieve(completionId, { signal: abort, maxRetries: 0, query }),
    { signal }, MAX_RESPONSE_BYTES, 'application/json');
    if (expectedHistoryId !== undefined) {
      requireValue(checkHistoryId(response.headers['x-q4t-chat-history']) === expectedHistoryId,
        'stored Chat history changed');
    }
    return this.#checkedCompletion(request, response, completionId, false, preserveToolArguments, false, received);
  }

  async storedTurn(completionId, input, { pageSize = 100, expectedCount, signal,
    shrinkOnPressure = false, preserveToolArguments = false, receivedSse, expectedHistoryId } = {}) {
    checkHistoryOptions(pageSize, expectedCount, shrinkOnPressure);
    const reader = this.#historyReader();
    const timeout = AbortSignal.timeout(reader.timeoutMs);
    const total = signal ? AbortSignal.any([timeout, signal]) : timeout;
    const request = clone(input);
    const inputs = storedTurnInputs(request, expectedCount, expectedHistoryId);
    if (inputs) expectedCount = inputs.length;
    const completion = await reader.#storedCompletion(completionId, request,
      { signal: total, preserveToolArguments, receivedSse, expectedHistoryId });
    const historyId = checkHistoryId(completion.headers['x-q4t-chat-history']);
    const messages = await reader.#storedMessages(completionId,
      { pageSize, expectedCount, signal: total, shrinkOnPressure, expectedHistoryId: historyId }, inputs);
    return { completion, messages, historyId };
  }

  async storedMessages(completionId, options = {}) {
    return this.#historyReader().#storedMessages(completionId, options);
  }

  async #storedMessages(completionId, { pageSize = 100, expectedCount, signal,
    shrinkOnPressure = false, requireHistoryId = false, expectedHistoryId }, inputs) {
    const history = new StoredMessages(completionId, expectedCount, expectedHistoryId);
    requireValue(typeof requireHistoryId === 'boolean', 'requireHistoryId must be boolean');
    checkHistoryOptions(pageSize, expectedCount, shrinkOnPressure);
    const timeout = AbortSignal.timeout(this.timeoutMs);
    const total = signal ? AbortSignal.any([timeout, signal]) : timeout;
    let remaining = 32 * 1024 * 1024;
    while (history.more) {
      total.throwIfAborted();
      const query = { order: 'asc', limit: pageSize };
      if (expectedHistoryId !== undefined) query.q4t_history_id = expectedHistoryId;
      if (history.after !== undefined) query.after = history.after;
      let response;
      try {
        response = await this.transaction((sdk, abort) =>
          sdk.chat.completions.messages.list(completionId, query, { signal: abort, maxRetries: 0 }),
        { signal: total }, Math.min(remaining, MAX_RESPONSE_BYTES), 'application/json');
      } catch (error) {
        if (!shrinkOnPressure || total.aborted) throw error;
        const smaller = history.reducedLimit(pageSize, error);
        if (smaller === undefined) throw error;
        pageSize = smaller;
        continue;
      }
      history.bindPage(response.headers, requireHistoryId);
      remaining -= response.raw.length;
      const source = new TextDecoder('utf-8', { fatal: true }).decode(response.raw);
      const page = parseJson(source, { exactNumbers: true });
      // SDK numbers may be rounded. Preserve exact decimals from the wire.
      requireValue(isDeepStrictEqual(response.value.body, JSON.parse(source)), 'SDK/wire stored Chat page differs');
      history.add(page, pageSize);
    }
    return history.finish(inputs);
  }

  async models(options) {
    const response = await this.transaction((sdk, signal) => sdk.models.list({ signal, maxRetries: 0 }),
      options, MAX_RESPONSE_BYTES, 'application/json');
    const raw = parseJson(new TextDecoder('utf-8', { fatal: true }).decode(response.raw));
    requireValue(raw.object === 'list' && Array.isArray(raw.data) && raw.data.some(m => m.id === this.model), 'served model missing');
    requireValue(isDeepStrictEqual(response.value.data, raw.data), 'SDK model interpretation differs');
    return { models: raw, ...response, value: undefined };
  }

  async capabilities(options) {
    const response = await this.transaction((sdk, signal) => sdk.get('/capabilities', { signal, maxRetries: 0 }),
      options, MAX_RESPONSE_BYTES, 'application/json');
    const raw = parseJson(new TextDecoder('utf-8', { fatal: true }).decode(response.raw));
    const interpreted = { ...response.value };
    delete interpreted._request_id;
    requireValue(isDeepStrictEqual(raw, interpreted), 'SDK/wire capability interpretation differs');
    return validateCapabilities(raw, this.model, this.protocolSha256, this.templateSha256);
  }

  // Explicit cancellation is independent of aborting a local Fetch. A receipt
  // says the server accepted the request, not that the original work drained.
  async cancel(input, { signal, sink } = {}) {
    const body = requestCredentials(input, true);
    const response = await this.transaction((sdk, abort) => writeSDK(sdk).post('/requests/cancel',
      { body, signal: abort, maxRetries: 0 }), { signal, sink }, 65536, 'application/json', 202);
    const raw = parseJson(new TextDecoder('utf-8', { fatal: true }).decode(response.raw));
    const interpreted = { ...response.value };
    delete interpreted._request_id;
    requireValue(isDeepStrictEqual(raw, { cancel_requested: true }) &&
      isDeepStrictEqual(raw, interpreted), 'invalid cancellation receipt');
    return raw;
  }

  async preflight(input, { includePrompt = false, includeTokenIds = false,
    protocolSha256 = this.protocolSha256, signal, sink } = {}) {
    requireValue(object(input) && typeof includePrompt === 'boolean' && typeof includeTokenIds === 'boolean',
      'invalid preflight arguments');
    const body = cloneRequest({ request: input, include_prompt: includePrompt, include_token_ids: includeTokenIds });
    const { request } = body;
    checkRequestOptions(request);
    const response = await this.transaction((sdk, abort) => writeSDK(sdk).post('/chat/preflight',
      { body, signal: abort, maxRetries: 0 }), { signal, sink }, 8 * 1024 * 1024, 'application/json');
    const interpreted = { ...response.value };
    delete interpreted._request_id;
    // Charge each requested token ID separately from the normal envelope limit.
    const previewSize = includeTokenIds && Array.isArray(interpreted.token_ids)
      ? Math.min(interpreted.token_ids.length, response.raw.length) : 0;
    const source = new TextDecoder('utf-8', { fatal: true }).decode(response.raw);
    const plan = readJsonValue(source, true, 65536 + previewSize);
    // The SDK exposes the signed 64-bit seed as a JS Number. Compare its
    // interpretation and return the exact wire value to the caller.
    const seed = plan.sampling?.seed;
    const sdkShape = seed instanceof ExactJsonNumber
      ? { ...plan, sampling: { ...plan.sampling, seed: Number(seed.lexeme) } } : plan;
    requireValue(isDeepStrictEqual(sdkShape, interpreted), 'SDK/wire preflight interpretation differs');
    checkPreflight(plan, request, includePrompt, includeTokenIds, protocolSha256);
    return plan;
  }

  async chat(input, options = {}) {
    return this.#chat(input, options);
  }

  // Persist the key and original request before sending. Neither method retries.
  async createStoredCompletion(input, { key, capabilities, ...options } = {}) {
    return this.#chat(input, options, { key, capabilities, lookup: false });
  }

  async recoverStoredCompletion(input, { key, capabilities, completionId, receivedSse, ...options } = {}) {
    return this.#chat(input, options, { key, capabilities, completionId, receivedSse, lookup: true });
  }

  async #chat(input, options, receipt) {
    const { preserveToolArguments = false, withHistoryId = false, expectedHistoryId } = options;
    requireValue(typeof withHistoryId === 'boolean' && (!withHistoryId || input?.store === true),
      'withHistoryId requires store=true');
    if (expectedHistoryId !== undefined) {
      requireValue(receipt?.lookup === true, 'expectedHistoryId requires a recovery request');
      checkHistoryId(expectedHistoryId);
    }
    requireValue(!Object.hasOwn(options, 'receivedSse'), 'receivedSse requires a recovery request');
    requireValue(typeof preserveToolArguments === 'boolean', 'preserveToolArguments must be boolean');
    // A receipt lookup adds q4t_replay_only and its value after validation.
    const request = cloneRequest(input, receipt?.lookup ? 2 : 0);
    const credentials = checkRequestOptions(request);
    requireValue(request.model === this.model, 'client requires the served model');
    checkChatMode(request, true);
    const headers = {};
    if (receipt) {
      const caps = validateCapabilities(receipt.capabilities, this.model, this.protocolSha256, this.templateSha256);
      checkCreationReceipt(request, receipt.key, caps, receipt.completionId);
      headers['Idempotency-Key'] = receipt.key;
      if (receipt.lookup) request.q4t_replay_only = true;
    }
    const expectedId = credentials?.request_id ?? receipt?.completionId;
    const received = receivedStream(receipt?.receivedSse, request, expectedId);
    const response = await this.transaction(async (sdk, signal) => {
      const result = await writeSDK(sdk).chat.completions.create(request, { signal, maxRetries: 0, headers });
      if (!request.stream) return result;
      const events = [];
      for await (const event of result) events.push(event);
      return events;
    }, options, MAX_RESPONSE_BYTES, request.stream ? 'text/event-stream' : 'application/json');
    const completion = this.#checkedCompletion(request, response, expectedId, request.stream,
      preserveToolArguments, receipt !== undefined && !credentials, received);
    if (!withHistoryId && expectedHistoryId === undefined) return completion;
    const historyId = checkHistoryId(completion.headers['x-q4t-chat-history']);
    requireValue(expectedHistoryId === undefined || historyId === expectedHistoryId, 'stored Chat history changed');
    return withHistoryId ? { completion, historyId } : completion;
  }

  #checkedCompletion(request, response, expectedId, stream, preserveToolArguments, generatedId, received) {
    try {
      const parsed = stream
        ? parseSseWire(response.raw, { requireUsage: request.stream_options?.include_usage === true, preserveToolArguments })
        : parseJsonWire(response.raw, { preserveToolArguments });
      if (stream) {
        requireValue(parsed.events.length === response.value.length &&
          parsed.events.every((event, i) => sdkStreamEventMatches(event, response.value[i])),
        'SDK/wire interpretation differs');
      } else {
        const interpreted = { ...response.value };
        delete interpreted._request_id;
        requireValue(isDeepStrictEqual([interpreted], parsed.events), 'SDK/wire interpretation differs');
      }
      requireValue((parsed.result.choices?.length ?? 1) === (request.n ?? 1), 'response choice count mismatch');
      requireValue(parsed.result.model === request.model && (expectedId === undefined || parsed.result.id === expectedId),
        'request/response identity mismatch');
      requireValue(!generatedId || /^chatcmpl-auto-[0-9a-f]{32}$/.test(parsed.result.id), 'unexpected generated Chat ID');
      validateOutputReceipts(request, parsed.result);
      validateToolSelection(request, parsed.result, { preserveToolArguments });
      checkReceivedStream(received, parsed.result);
      return { ...parsed.result, raw: response.raw, headers: response.headers };
    } catch (error) {
      error.capture = [{ raw: response.raw, status: response.status, headers: response.headers,
        transport_eof: true, automatic_retry: false }];
      throw error;
    }
  }
}
