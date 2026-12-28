import { createHash, createHmac, timingSafeEqual } from 'node:crypto';
import { isDeepStrictEqual } from 'node:util';
import { isIP } from 'node:net';
import { domainToASCII, domainToUnicode } from 'node:url';

/** An API error delivered as a Responses event. */
export class ResponseStreamError extends Error {
  constructor(event, responseId) {
    super(event.message || 'Responses stream error');
    this.name = 'ResponseStreamError';
    this.event = event;
    this.response_id = responseId;
    this.code = event.code;
    this.param = event.param;
    this.sequence_number = event.sequence_number;
  }
}

export class ResponseStreamProtocolError extends Error {
  constructor(message, responseId) {
    super(message);
    this.name = 'ResponseStreamProtocolError';
    this.response_id = responseId;
  }
}

const terminals = new Map([
  ['response.completed', 'completed'],
  ['response.failed', 'failed'],
  ['response.incomplete', 'incomplete'],
]);
const snapshots = new Set(['response.created', 'response.queued', 'response.in_progress']);
const storedTerminals = new Set([...terminals.values(), 'cancelled']);
const textOnly = new Set(['harassment', 'harassment/threatening', 'hate', 'hate/threatening',
  'illicit', 'illicit/violent', 'sexual/minors']);
const categories = [...textOnly, 'self-harm', 'self-harm/instructions', 'self-harm/intent',
  'sexual', 'violence', 'violence/graphic'];
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const keys = (value, names) => object(value) && Object.keys(value).length === names.length &&
  names.every(name => Object.hasOwn(value, name));
const shortText = (value, limit) => typeof value === 'string' && value.length > 0 &&
  !/[\uD800-\uDFFF]/u.test(value) && new TextEncoder().encode(value).length <= limit;

function sortedKeys(_, value) {
  return object(value) ? Object.fromEntries(Object.keys(value).sort().map(k => [k, value[k]])) : value;
}

// Unlike strict JS identity, the service compares -0 and 0 as the same
// JSON number. Don't coerce missing fields, null, strings or booleans.
function sameDeclaration(a, b) {
  if (isDeepStrictEqual(a, b)) return true;
  return storedToolJson(a) && storedToolJson(b) &&
    JSON.stringify(a, sortedKeys) === JSON.stringify(b, sortedKeys);
}

function declarationSnapshot(value) {
  // Event comparisons use strict identity. Normalize only the private copy.
  function normalize(v) {
    if (v === 0) return 0;
    if (v && typeof v === 'object') {
      for (const k of Object.keys(v)) v[k] = normalize(v[k]);
    }
    return v;
  }
  return normalize(structuredClone(value));
}

function promptSignature(value, id, resolved) {
  if (value == null) return null;
  const { version, variables } = value;
  if (!object(value) || Object.keys(value).some(k => !['id', 'version', 'variables'].includes(k)) ||
      !shortText(value.id, 128) || /[^A-Za-z0-9_-]/.test(value.id) ||
      ((resolved || version != null) && (typeof version !== 'string' || !/^[1-9][0-9]{0,8}$/.test(version)))) {
    throw new ResponseStreamProtocolError('Invalid response prompt identity', id);
  }
  if (variables != null && (!object(variables) || Object.keys(variables).length > 64 ||
      Object.keys(variables).some(k => !shortText(k, 64) || /[\x00-\x20\x7f{}]/.test(k)) ||
      Object.values(variables).some(v => typeof v !== 'string' &&
        !['input_text', 'input_image', 'input_file'].includes(v?.type)))) {
    throw new ResponseStreamProtocolError('Invalid prompt variables', id);
  }
  // Pin a digest, never the inline file bytes or the caller's mutable object.
  try {
    const digest = createHash('sha256').update(JSON.stringify([value.id, variables], sortedKeys)).digest('hex');
    return Object.freeze({ digest, version: version ?? null });
  } catch {
    throw new ResponseStreamProtocolError('Invalid prompt variables', id);
  }
}

function matchPrompt(requested, actual, id) {
  if (requested === undefined || requested === actual) return;
  if (requested && actual && requested.digest === actual.digest &&
      (requested.version === null || requested.version === actual.version)) return;
  throw new ResponseStreamProtocolError('Response prompt differs from request or stream', id);
}

function textSignature(text, id, requested) {
  // Keep only explicitly submitted settings. A cursor never retains the schema.
  const fmt = requested?.digest === null ? null : text?.format;
  const verbosity = requested?.verbosity === null ? null : text?.verbosity ?? null;
  if (verbosity !== null && !['low', 'medium', 'high'].includes(verbosity)) {
    throw new ResponseStreamProtocolError('Invalid response verbosity', id);
  }
  if (fmt == null && verbosity === null) return undefined;
  function formatKeys(key, value) {
    if (typeof value === 'number' && !Number.isFinite(value)) throw new TypeError();
    return sortedKeys(key, value);
  }
  try {
    const digest = fmt == null ? null :
      createHash('sha256').update(JSON.stringify(fmt, formatKeys)).digest('hex');
    return Object.freeze({ digest, verbosity });
  } catch {
    throw new ResponseStreamProtocolError('Invalid response format', id);
  }
}

// Only newly retained, inexact history numbers take this path. Match
// Python's Decimal spelling in _history_json, including significant
// trailing zeros. Keep the original token on the page for application use.
function historyNumberKey(value) {
  const raw = value.rawJSON;
  if (raw.length > 16384 || !Number.isFinite(Number(raw))) throw new TypeError();
  if (!/[.eE]/.test(raw)) return value;
  const sign = raw.startsWith('-') ? '-' : '';
  const [mantissa, exponent = '0'] = raw.slice(sign.length).toLowerCase().split('e');
  const [whole, fraction = ''] = mantissa.split('.');
  const digits = (whole + fraction).replace(/^0+/, '') || '0';
  const power = Number(exponent) - fraction.length;
  if (!Number.isSafeInteger(power)) throw new TypeError();
  const point = digits.length + power;
  if (power <= 0 && point >= -5) {
    const text = power === 0 ? digits : point <= 0 ? '0.' + '0'.repeat(-point) + digits :
      digits.slice(0, point) + '.' + digits.slice(point);
    return JSON.rawJSON(sign + text);
  }
  const coefficient = digits.length > 1 ? digits[0] + '.' + digits.slice(1) : digits;
  return JSON.rawJSON(sign + coefficient + 'E' + (point > 0 ? '+' : '') + (point - 1));
}

function toolDigest(value, id) {
  function toolKeys(key, v) {
    if (typeof v === 'number' && !Number.isFinite(v)) throw new TypeError();
    // Preserve the decimal token, not the enumerated {rawJSON: ...}
    // properties of the wrapper, when binding a local history to a cursor.
    if (object(v) && JSON.isRawJSON?.(v)) return historyNumberKey(v);
    return sortedKeys(key, v);
  }
  try {
    return createHash('sha256').update(JSON.stringify(value, toolKeys)).digest('hex');
  } catch {
    throw new ResponseStreamProtocolError('Invalid tool settings', id);
  }
}

function toolPin(request, id, history, proposals, profile) {
  // Bind the submitted JSON, including nulls and options absent from the
  // response (e.g. seed). Only the digest survives on the cursor.
  const values = Object.keys(request).length ? { request } : {};
  if (history != null) values.history = history;
  if (proposals != null) values.proposals = proposals;
  if (profile != null) values.prompt_scores = profile;
  return toolDigest(values, id);
}

function indexedDeclarations(tools, id, request = false) {
  // Native bindings publish their original index and public declaration.
  return tools.flatMap((tool, i) => {
    if (request && ['code_interpreter','shell'].includes(tool?.type)) {
      const view = structuredClone(tool);
      writePublicTools([view]);
      return [[i, toolDigest(view, id)]];
    }
    return ['file_search','tool_search'].includes(tool?.type) ||
      webSearchTypes.includes(tool?.type) || directSelections.includes(tool?.type)
      ? [[i, toolDigest(tool, id)]] : [];
  });
}

function toolCallLimit({max_tool_calls: limit}, id) {
  if (limit != null && (!Number.isInteger(limit) || limit < 1 || limit > 2147483647)) {
    throw new ResponseStreamProtocolError('Invalid native tool call limit', id);
  }
  return limit;
}

// Shared with the local tool-followup binding check, before any SDK request.
export function agentConfiguration(value, id) {
  if (value == null) return value;
  // The scheduler caps its effective limit without changing the submitted value.
  if (!object(value) || !Object.hasOwn(value,'enabled') || typeof value.enabled !== 'boolean' ||
      Object.keys(value).some(k => !['enabled','max_concurrent_subagents'].includes(k)) ||
      (Object.hasOwn(value,'max_concurrent_subagents') &&
        (!Number.isInteger(value.max_concurrent_subagents) || value.max_concurrent_subagents < 0)))
    throw new ResponseStreamProtocolError('Invalid multi-agent configuration',id);
  return {...value};
}

function toolSettings(request, id, stored = false) {
  // Partial readers do not have the full request. A registered prompt
  // can supply omitted settings even on a complete stored lookup.
  const defaults = stored && request.prompt == null;
  const {tool_choice: choice = defaults ? 'auto' : undefined} = request;
  if (stored && choice === null) throw new ResponseStreamProtocolError('Invalid null tool choice', id);
  const { tools } = request;
  if (stored && tools !== undefined && !Array.isArray(tools)) {
    throw new ResponseStreamProtocolError('Invalid original tools', id);
  }
  const emptyCatalog = stored && (tools !== undefined ? !tools.length :
    defaults && request.session == null && request.agent == null);
  const parallel = request.parallel_tool_calls ??
    (defaults || request.parallel_tool_calls === null ? true : undefined);
  if (parallel != null && typeof parallel !== 'boolean') {
    throw new ResponseStreamProtocolError('Invalid parallel tool setting', id);
  }
  const limit = toolCallLimit(request, id);
  // ResponsesExecution and the wire projector use a required singleton
  // for these explicit choices. Keep the original shape pinned on resume.
  const projected = ['local_shell', 'web_search', 'web_search_2025_08_26'].includes(choice?.type)
    ? { type: 'allowed_tools', mode: 'required', tools: [choice] } : choice;
  return {agent:agentConfiguration(request.multi_agent,id),
    choice: projected == null ? null : toolDigest(projected, id), parallel, limit: limit ?? null,
    promptTools: request.prompt == null ? null : {},
    inheritText: request.text === undefined,
    selection: cacheSelection(request, id, defaults),
    mayPrewarm: request.prompt_cache_options === undefined,
    stored, emptyCatalog, checkLimit: defaults || limit !== undefined};
}

function withRegisteredDefaults(request, catalog) {
  if (!catalog) return request;
  const result = {...request};
  for (const [key,value] of Object.entries(catalog[0])) if (result[key] === undefined) result[key] = value;
  return result;
}

function toolPolicy(original, id, cursor, history, proposals, stored, profile, catalog) {
  const request = withRegisteredDefaults(original, catalog);
  let pin;
  if (cursor) {
    pin = toolPin(original, id, history, proposals, catalog ? [...profile,catalog] : profile);
    if (cursor._toolPin != null && pin !== cursor._toolPin) {
      throw new ResponseStreamProtocolError('Input, generation options, reader mode or tool settings changed on resume', id);
    }
  }
  const settings = toolSettings(request, id, stored);
  if (cursor && settings.promptTools) Object.assign(settings.promptTools, cursor._promptTools);
  const clientTools = Array.isArray(request.tools) ? [] : null;
  if (clientTools) toolRows(request.tools, id, { clientTools });
  const searches = clientTools ? indexedDeclarations(request.tools, id, true) : [];
  return { ...settings, pin, clientTools, searches };
}

function checkAgentEcho(resource, id, expected, stored) {
  // Native responses omit this option. An explicit echo cannot change it.
  if (resource.multi_agent !== undefined) {
    const echoed = agentConfiguration(resource.multi_agent,id);
    if ((stored || expected !== undefined) && !sameDeclaration(echoed,expected))
      throw new ResponseStreamProtocolError('Response multi-agent configuration differs from request',id);
  }
}

function checkToolSettings(resource, id, policy) {
  const {choice, parallel, limit, stored, checkLimit, promptTools, emptyCatalog,
    inheritText, projectedLimits = stored, localBudget = false} = policy;
  const native = Object.hasOwn(resource, 'created_at');
  checkAgentEcho(resource,id,policy.agent,stored);
  const resolved = checkSelection(resource, id, policy, native);
  // Discovery and additional_tools do not rewrite the initial definitions.
  if (emptyCatalog && (native || Object.hasOwn(resource, 'tools')) &&
      (!Array.isArray(resource.tools) || resource.tools.length)) {
    throw new ResponseStreamProtocolError('Expected empty initial tool catalog', id);
  }
  // A prompt can supply the initial options, but those options cannot
  // change during this response. The echo never grants dispatch rights.
  if (promptTools) {
    if (inheritText) {
      const text = Object.hasOwn(resource, 'text') ? resource.text : undefined;
      if (text !== undefined && (!text || typeof text !== 'object' || Array.isArray(text))) {
        throw new ResponseStreamProtocolError('Invalid prompt text object', id);
      }
      if (text && Object.hasOwn(text, 'format') && text.format !== undefined) {
        const fmt = text.format?.type;
        if (!['text', 'json_schema', 'json_object'].includes(fmt)) {
          throw new ResponseStreamProtocolError('Invalid prompt text format', id);
        }
        if (promptTools.format != null && promptTools.format !== fmt) {
          throw new ResponseStreamProtocolError('Prompt tool setting changed during response', id);
        }
        promptTools.format = fmt;
      } else if (native && promptTools.format != null) {
        throw new ResponseStreamProtocolError('Missing prompt text format', id);
      }
    }
    for (const key of ['tool_choice', 'parallel_tool_calls', 'max_tool_calls']) {
      if (!Object.hasOwn(resource, key) || resource[key] === undefined) {
        if (native && stored) throw new ResponseStreamProtocolError('Missing prompt tool setting', id);
        continue;
      }
      let value = resource[key];
      if (key === 'tool_choice') {
        if (!['none', 'auto', 'required'].includes(value) && typeof value?.type !== 'string') {
          throw new ResponseStreamProtocolError('Invalid prompt tool choice', id);
        }
        // Bind resolved access along with tool choice without storing either in the cursor.
        value = toolDigest(resolved ? [value,resolved] : value, id);
      } else if (key === 'parallel_tool_calls') {
        if (typeof value !== 'boolean') throw new ResponseStreamProtocolError('Invalid prompt tool parallelism', id);
      } else {
        value = toolCallLimit(resource, id);
      }
      if (Object.hasOwn(promptTools, key) && promptTools[key] !== value) {
        throw new ResponseStreamProtocolError('Prompt tool setting changed during response', id);
      }
      promptTools[key] = value;
    }
  }
  if (choice != null && (native || Object.hasOwn(resource, 'tool_choice')) &&
      toolDigest(resource.tool_choice ?? null, id) !== choice) {
    throw new ResponseStreamProtocolError('Response tool choice differs from request', id);
  }
  // Item-only readers can apply a stricter local budget than the projection.
  // Stored readers instead have the complete original submission.
  const local = !native && localBudget;
  if (!native && !projectedLimits) return native;
  if (parallel != null && (native || Object.hasOwn(resource, 'parallel_tool_calls')) &&
      resource.parallel_tool_calls !== parallel &&
      !(local && parallel === false && resource.parallel_tool_calls === true)) {
    throw new ResponseStreamProtocolError('Response tool limits differ from request', id);
  }
  if (checkLimit && (native || Object.hasOwn(resource, 'max_tool_calls'))) {
    const actual = resource.max_tool_calls;
    const tighter = local && limit != null && (actual === null || limit < toolCallLimit(resource, id));
    if (actual !== limit && !tighter) {
      throw new ResponseStreamProtocolError('Response tool limits differ from request', id);
    }
  }
  return native;
}

function checkToolPolicy(resource, id, policy) {
  const native = checkToolSettings(resource, id, policy);
  const {clientTools, searches} = policy;
  // Check the original public declarations. Later discoveries and
  // replacements belong to the separate active catalog used for calls.
  if (clientTools && (Object.hasOwn(resource, 'tools') || (native && (clientTools.length || searches.length)))) {
    const returned = [];
    toolRows(resource.tools, id, { clientTools: returned, echo: true });
    if (!isDeepStrictEqual(indexedDeclarations(resource.tools, id), searches)) {
      throw new ResponseStreamProtocolError('Response search declaration, interpreter or computer tool differs from request', id);
    }
    const reason = 'Response client tool declaration differs from request';
    if (returned.length !== clientTools.length) throw new ResponseStreamProtocolError(reason, id);
    for (const [i, [actual, target]] of returned.entries()) {
      const [expected, bound] = clientTools[i];
      if (!matchesProjection(actual, expected, native) || (bound != null && target !== bound)) {
        throw new ResponseStreamProtocolError(reason, id);
      }
    }
  }
}

const generationSettings = ['max_output_tokens', 'temperature', 'top_p', 'instructions'];

function checkGenerationSettings(resource, original, responseId, snapshot = false) {
  for (const name of generationSettings) {
    const expected = original[name];
    if (expected == null ||
        (snapshot && !Object.hasOwn(resource, name) && !Object.hasOwn(resource, 'created_at'))) continue;
    if (typeof expected !== (name === 'instructions' ? 'string' : 'number') || resource[name] !== expected) {
      throw new ResponseStreamProtocolError('Response differs from original settings', responseId);
    }
  }
}

function inferenceSettings(request, id) {
  if (Object.hasOwn(request,'model') &&
      (!shortText(request.model,256) || /[\x00-\x20\x7f]/.test(request.model))) {
    throw new ResponseStreamProtocolError('Invalid request model', id);
  }
  // These explicit choices also apply to partial projections.
  const expected = {};
  if (request.service_tier != null &&
      !['auto', 'default', 'flex', 'scale', 'priority', 'fast', 'ultrafast'].includes(request.service_tier)) {
    throw new ResponseStreamProtocolError('Invalid service tier preference', id);
  }
  if (request.text === null || request.text?.format === null) {
    throw new ResponseStreamProtocolError('Invalid null response text settings', id);
  }
  if (request.text !== undefined && !object(request.text)) {
    throw new ResponseStreamProtocolError('Invalid response text object', id);
  }
  for (const name of generationSettings) {
    const value = request[name];
    if (value == null) continue;
    let valid;
    if (name === 'instructions') valid = typeof value === 'string' &&
      (value.length <= (16 << 20) || codePoints(value) <= (16 << 20));
    else if (name === 'max_output_tokens') valid = Number.isInteger(value) && value >= 1 && value <= 2147483647;
    else valid = Number.isFinite(value) && value >= 0 && value <= (name === 'temperature' ? 2 : 1);
    if (!valid) throw new ResponseStreamProtocolError('Invalid generation option', id);
    (expected.generation ??= {})[name] = value;
  }
  if (request.truncation != null) {
    if (!['auto', 'disabled'].includes(request.truncation)) {
      throw new ResponseStreamProtocolError('Invalid truncation option', id);
    }
    expected.truncation = request.truncation;
  }
  const fields = request.reasoning;
  if (fields == null) return expected;
  if (!object(fields)) throw new ResponseStreamProtocolError('Invalid reasoning object', id);
  if (Object.keys(fields).some(k => fields[k] !== undefined &&
      !['effort','mode','context','summary','generate_summary'].includes(k))) {
    throw new ResponseStreamProtocolError('Invalid reasoning option', id);
  }
  const reasoning = {};
  for (const [name, choices] of [
    ['effort', ['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max']],
    ['mode', ['standard', 'pro']],
    ['context', ['auto', 'current_turn', 'all_turns']],
    ['summary', ['auto', 'concise', 'detailed']],
    ['generate_summary', ['auto', 'concise', 'detailed']],
  ]) {
    const option = fields[name];
    if (option === undefined || (option === null && name !== 'mode')) continue;
    if (!choices.includes(option)) throw new ResponseStreamProtocolError('Invalid reasoning option', id);
    const key = name === 'generate_summary' ? 'summary' : name;
    const value = key === 'context' && option === 'auto' ? 'all_turns' : option;
    if (Object.hasOwn(reasoning, key) && reasoning[key] !== value) {
      throw new ResponseStreamProtocolError('Conflicting reasoning summaries', id);
    }
    reasoning[key] = value;
  }
  if (Object.keys(reasoning).length) expected.reasoning = reasoning;
  return expected;
}

const metadataRecord = value => value != null && typeof value === 'object' &&
  [Object.prototype, null].includes(Object.getPrototypeOf(value));

const operationTextFields = ['user', 'safety_identifier', 'personality'];

function validOperationText(key, value) {
  // Stored tasks can predate the 128-character safety_identifier limit.
  return typeof value === 'string' && codePoints(value) <= 4096 &&
    !/[\ud800-\udfff]/u.test(value) &&
    (key !== 'personality' || ['friendly', 'pragmatic'].includes(value));
}

function operationText(request, id, complete) {
  const expected = {};
  for (const key of operationTextFields) {
    if (!Object.hasOwn(request, key) || request[key] === undefined) {
      if (complete) expected[key] = null;
      continue;
    }
    const value = request[key];
    if ((key === 'personality' || value !== null) && !validOperationText(key, value)) {
      throw new ResponseStreamProtocolError('Invalid original Response field: ' + key, id);
    }
    // StringOption omits null identifiers but preserves empty strings.
    expected[key] = value;
  }
  return expected;
}

function imageSelection(request, id, complete, prefix) {
  // Prompt expansion precedes ImageOptions. History and reference resolution follow it.
  const explicit = Object.hasOwn(request,'image') && request.image !== undefined;
  if (explicit) {
    const fields = request.image;
    if (!metadataRecord(fields) || Object.keys(fields).some(key => key !== 'context_compression'))
      throw new ResponseStreamProtocolError('Invalid request image policy', id);
    const policy = fields.context_compression === undefined ? 'auto' : fields.context_compression;
    if (!['auto','enabled','disabled'].includes(policy))
      throw new ResponseStreamProtocolError('Invalid request image policy', id);
    if (policy !== 'auto') return [policy];
  }
  const partial = !explicit && !complete;

  let count = 0;
  for (const rows of [prefix,request.input]) {
    if (!Array.isArray(rows)) continue;
    for (const row of rows) {
      if (row?.role !== 'user' || !Array.isArray(row.content)) continue;
      for (const part of row.content) {
        if (part?.type === 'input_image' && ++count >= 2) {
          // A partial request could hide an explicit override, but both choices publish a mode.
          return partial ? ['enabled','disabled'] : ['enabled'];
        }
      }
    }
  }
  if (partial) return [null,'enabled','disabled'];
  // Omitted auto publishes a field only when it is enabled.
  const single = explicit ? 'disabled' : null;
  if ((request.prompt != null && prefix == null) || request.agent != null || request.session != null ||
      (!complete && request.input === undefined)) return [single,'enabled'];
  return [single];
}

function resolvedImage(resource, id) {
  if (!Object.hasOwn(resource, 'image')) return null;
  const image = resource.image;
  if (!metadataRecord(image) || Object.keys(image).length !== 1 || !Object.hasOwn(image,'context_compression') ||
      !['enabled','disabled'].includes(image.context_compression))
    throw new ResponseStreamProtocolError('Invalid resolved image policy', id);
  return image.context_compression;
}

function queueAgentWait(queues, row, key, id) {
  if (row.action !== 'wait_agent' || typeof key !== 'string') return;
  const parent = row.agent == null ? 'root' : row.agent.agent_name;
  const {target} = jsonObject(row.arguments,id,'agent arguments');
  if (typeof parent === 'string' && parent && typeof target === 'string' &&
      target.startsWith(parent + '/') && target.length > parent.length + 1) {
    if (!queues.has(target)) queues.set(target,new Set());
    queues.get(target).add(key);
  }
}

function consumeWaitChild(queues, waiting, row) {
  // One child message per open wait. Only the call output settles it.
  if ((row?.type === 'message' || row?.type == null) && row?.role === 'assistant' &&
      ['completed','incomplete'].includes(row.status)) {
    const queue = queues.get(row.agent?.agent_name);
    if (queue) for (const key of queue) {
      queue.delete(key);
      if (waiting.has(key)) return true;
    }
  }
  return false;
}

function turnSources(request, complete, template, history, id) {
  // Only the original visible history is available here. Never expand
  // private prefixes, sealed data or media in a client reader.
  const context = request.reasoning?.context;
  const prompt = request.prompt != null && template == null;
  const managed = request.agent != null || request.session != null;
  const implicit = managed || (prompt && request.reasoning === undefined);
  if (context !== 'current_turn' && (context != null || (complete && !implicit))) return false;
  if (!freshInput(request) && !creationSource(request)) return null;
  // History and template bindings are validated by the tool reader.
  // Only visible originals can supply removal IDs.
  const items = value => Array.isArray(value) && value.length <= 4096 ? value : [];
  const prior = history?.inherited?.items, inherited = items(prior);
  const refs = new Map(items(history?.referenced_items).filter(r => applicationId(r?.id)).map(r => [r.id,r]));
  const tail = typeof request.input === 'string' ? [{role:'user'}] : items(request.input);
  const rows = [...inherited,...items(template),...tail];
  const missing = prior == null && (request.previous_response_id != null || request.conversation != null);
  const gap = prompt ? inherited.length : (missing || managed ? 0 : -1);
  const known = new Set(items(history?.sealed_prefix?.items).map(r => r?.id).filter(applicationId));
  const queues = new Map(), waiting = new Set(), children = new Set();
  for (let i = 0; i < rows.length; ++i) {
    const key = rows[i]?.id;
    if (applicationId(key)) known.add(key);
    if (itemReference(rows[i]) && refs.has(key)) rows[i] = refs.get(key);
    const row = rows[i], call = row?.call_id;
    if (row?.type === 'multi_agent_call' && typeof call === 'string') {
      waiting.add(call);
      queueAgentWait(queues,row,call,id);
    } else if (row?.type === 'multi_agent_call_output') waiting.delete(call);
    else if (consumeWaitChild(queues,waiting,row)) children.add(i);
  }
  const required = new Set(), eligible = new Map();
  const anonymous = [];
  let boundary = false, possible = false, compacted = false;
  for (let i = rows.length - 1; i >= 0; --i) {
    if (i + 1 === gap) possible = true;
    if (children.has(i)) continue;
    const row = rows[i], key = row?.id, kind = row?.type;
    if (itemReference(row)) {
      if (possible && applicationId(key)) eligible.set(key,i);
      possible = true;
    } else if (kind === 'compaction') {
      possible = compacted = true;
    } else if (kind === 'mcp_approval_response') {
      // The decision is user input. The proposal is assistant output.
      boundary = possible = true;
    } else if (kind === 'message' || kind == null) {
      if (row?.role === 'user') boundary = possible = true;
      else if (row?.agent != null && row.agent.agent_name !== 'root') possible = true;
    } else if (possible && kind === 'reasoning') {
      const active = row.summary?.length || (Array.isArray(row.content) && row.content.some(p => p?.text));
      if (active || row.encrypted_content != null) {
        if (key == null) anonymous.push([i, Boolean(active && boundary && !compacted)]);
        else if (applicationId(key)) {
          eligible.set(key,i);
          if (active && boundary && !compacted) required.add(key);
        }
      }
    }
  }
  return {gap,known,required,eligible,anonymous};
}

function turnIds(resource, id, policy = null) {
  const rows = resource?.input_transformations;
  if (rows === undefined) return null;
  const invalid = new ResponseStreamProtocolError('Invalid response input transformations',id);
  if (!Array.isArray(rows) || !rows.length || rows.length > 4096 || policy === false ||
      (resource.reasoning?.context !== undefined && resource.reasoning.context !== 'current_turn')) throw invalid;
  const seen = new Set();
  for (const row of rows) {
    if (!metadataRecord(row) || Object.keys(row).length !== 4 ||
        !['id','type','action','reason'].every(k => Object.hasOwn(row,k)) ||
        !applicationId(row.id) || seen.has(row.id) || row.type !== 'reasoning' ||
        row.action !== 'removed' || row.reason !== 'turn_boundary') throw invalid;
    seen.add(row.id);
  }
  if (policy) {
    const {gap,known,required,eligible} = policy;
    for (const key of required) if (!seen.has(key)) throw invalid;
    // Generated IDs must fit between the visible anchors in order.
    const {anonymous} = policy;
    let last = -1, pending = [], remaining = anonymous.length;
    for (const key of [...seen, null]) {
      if (key !== null && !eligible.has(key)) {
        if (known.has(key)) throw invalid;
        pending.push(key);
        continue;
      }
      const limit = eligible.get(key) ?? Infinity;
      if (limit <= last) throw invalid;
      let need = 0, slots = 0;
      while (remaining && anonymous[remaining-1][0] < limit) {
        --remaining;
        ++slots;
        if (anonymous[remaining][1]) ++need;
      }
      // Unknown originals can account for IDs only in their own segment.
      const visible = last < gap && gap <= limit ? (need ? pending.slice(-need) : []) : pending;
      if (visible.length < need || visible.length > slots ||
          visible.some(k => !/^item_[0-9a-f]{32}$/.test(k))) throw invalid;
      last = limit;
      pending = [];
    }
  }
  return [...seen];
}

function createControls(request, id, complete) {
  if (request.input_transformations !== undefined || request.tool_usage !== undefined)
    throw new ResponseStreamProtocolError('Output field in original request', id);
  // Public Responses omit these fields. Validate the submitted controls
  // locally and never include caller values in errors.
  const {stream, stream_options:options, seed, request_timeout_ms:timeout} = request;
  if (stream != null && typeof stream !== 'boolean')
    throw new ResponseStreamProtocolError('Invalid original stream flag', id);
  if (options != null && (((complete || stream !== undefined) && stream !== true) ||
      !metadataRecord(options) || Object.keys(options).some(k => k !== 'include_obfuscation' && options[k] !== undefined) ||
      (options.include_obfuscation !== undefined && typeof options.include_obfuscation !== 'boolean'))) {
    throw new ResponseStreamProtocolError('Invalid original stream_options', id);
  }
  // Match JSON omission of undefined. Long windows imply background work
  // even for a partial projection that omitted the flag.
  let extended = false;
  const background = request.background_options;
  if (background !== undefined) {
    if (!metadataRecord(background) || Object.keys(background).some(k =>
        !['completion_window','continuation_id'].includes(k) && background[k] !== undefined))
      throw new ResponseStreamProtocolError('Invalid original background options', id);
    const {completion_window:window = 'soonest', continuation_id:hint = ''} = background;
    if (typeof hint !== 'string' || /[\ud800-\udfff]/u.test(hint) || !['soonest','2h','8h'].includes(window))
      throw new ResponseStreamProtocolError('Invalid original background options', id);
    extended = window !== 'soonest';
    if (extended && (stream === true || options != null ||
        ((complete || request.background !== undefined) && request.background !== true) ||
        ![undefined,null,'auto','default'].includes(request.service_tier)))
      throw new ResponseStreamProtocolError('Incompatible original background window', id);
  }
  const audio = request.q4t_audio;
  if (audio !== undefined) {
    // Undefined members are omitted on the wire. Only the service can
    // resolve a name or authorize a custom voice.
    const only = (value, fields) => metadataRecord(value) &&
      fields.every(k => Object.hasOwn(value,k)) &&
      Object.keys(value).every(k => fields.includes(k) || value[k] === undefined);
    if (!only(audio, ['format','voice']) || audio.format !== 'pcm16')
      throw new ResponseStreamProtocolError('Invalid original speech options', id);
    const voice = only(audio.voice, ['id']) ? audio.voice.id : audio.voice;
    if (!shortText(voice, 4 * 256) || voice.includes('\0') || codePoints(voice) > 256)
      throw new ResponseStreamProtocolError('Invalid original speech voice', id);
  }
  // JSON.stringify emits decimal values outside int64 at both rounded limits.
  if (seed != null && (!Number.isInteger(seed) || Math.abs(seed) >= 2 ** 63))
    throw new ResponseStreamProtocolError('Invalid original seed', id);
  if (timeout != null && (!Number.isInteger(timeout) || timeout < 1 || timeout > 10800000))
    throw new ResponseStreamProtocolError('Invalid original request_timeout_ms', id);
  const {request_id:key, cancel_token:token} = request;
  if (key !== undefined || token !== undefined) {
    if (typeof key !== 'string' || !/^[A-Za-z0-9_-]{1,128}$/.test(key) ||
        key.startsWith('chatcmpl-auto-') || key.startsWith('cmpl-auto-') ||
        typeof token !== 'string' || !/^[0-9a-f]{64}$/.test(token))
      throw new ResponseStreamProtocolError('Invalid original cancellation fields', id);
  }
  return extended;
}

function operationSettings(request, id, stored = false, prefix, history, effective = request) {
  // Generic readers may receive only some options. Stored lookups bind the
  // complete request, including defaults for fields omitted on the wire.
  const extended = createControls(request, id, stored);
  const expected = operationText(request, id, stored);
  expected.turns = turnSources(effective, stored, prefix, history, id);
  if (stored || request.q4t_audio !== undefined) expected.q4t_audio = request.q4t_audio !== undefined;
  expected.image = imageSelection(request, id, stored, prefix);
  for (const [key, fallback] of [['background', false], ['store', true]]) {
    if (!stored && (!Object.hasOwn(request, key) || request[key] === undefined)) continue;
    const value = request[key] ?? fallback;
    if (typeof value !== 'boolean') throw new ResponseStreamProtocolError('Invalid operation flag', id);
    expected[key] = value;
  }
  if (extended) Object.assign(expected, {background:true, service_tier:'default'});
  if (stored || (Object.hasOwn(request, 'metadata') && request.metadata !== undefined)) {
    const tags = request.metadata ?? {};
    if (!metadataRecord(tags) || Object.keys(tags).length > 16 ||
        Object.entries(tags).some(([k, v]) => codePoints(k) > 64 ||
          typeof v !== 'string' || codePoints(v) > 512)) {
      throw new ResponseStreamProtocolError('Invalid operation metadata', id);
    }
    expected.metadata = { ...tags };
  }
  return expected;
}

function checkQueue(phase, background, id) {
  // A projected response.queued event can omit the status field.
  if (phase === 'queued' && background === false) {
    throw new ResponseStreamProtocolError('Queued Response differs from original operation', id);
  }
}

// A projected result can retain calls or an answer without a timestamp.
function carriesOutput(resource) {
  return Array.isArray(resource.output) && resource.output.length > 0;
}

function checkOperation(resource, expected, id, stored = false) {
  const full = stored || Object.hasOwn(resource, 'created_at');
  checkQueue(resource?.status, expected.background, id);
  for (const [key, value] of Object.entries(expected)) {
    if (key === 'turns') {
      turnIds(resource,id,value);
      continue;
    }
    if (key === 'service_tier') {
      // Minimal tool projections can omit generation settings.
      if (Object.hasOwn(resource, key) && resource[key] !== undefined && resource[key] !== value)
        throw new ResponseStreamProtocolError('Response tier conflicts with background window', id);
      continue;
    }
    if (key === 'q4t_audio') {
      if (!value && Object.hasOwn(resource, key))
        throw new ResponseStreamProtocolError('Unexpected speech receipt', id);
      continue;
    }
    if (key === 'image') {
      const actual = resolvedImage(resource, id);
      const terminal = resource.object === 'response' && terminals.has('response.' + resource.status);
      if (actual === null && !full && !terminal && !carriesOutput(resource)) continue;
      if (!value.includes(actual))
        throw new ResponseStreamProtocolError('Response image policy differs from request', id);
      // A resolved prompt may be the first proof of the effective mode.
      expected.image = [actual];
      continue;
    }
    if (operationTextFields.includes(key)) {
      if (Object.hasOwn(resource, key)) {
        if (typeof resource[key] !== 'string' || resource[key] !== value) {
          throw new ResponseStreamProtocolError('Response differs from original field: ' + key, id);
        }
      } else if (value !== null && (full || carriesOutput(resource))) {
        throw new ResponseStreamProtocolError('Missing original Response field: ' + key, id);
      }
      continue;
    }
    if (!full && !Object.hasOwn(resource, key)) continue;
    const actual = resource?.[key];
    if (key === 'metadata') {
      if (!metadataRecord(actual) || Object.keys(value).length !== Object.keys(actual).length ||
          Object.entries(value).some(([k, v]) => !Object.hasOwn(actual, k) || actual[k] !== v)) {
        throw new ResponseStreamProtocolError('Response metadata differs from original operation', id);
      }
    } else if (actual !== value) {
      throw new ResponseStreamProtocolError('Response flag differs from original operation', id);
    }
  }
}

function creationSource(request) {
  return ['input', 'instructions', 'previous_response_id', 'conversation', 'prompt']
    .some(k => Object.hasOwn(request, k) && request[k] != null);
}

function freshInput(request) {
  return (request?.input != null || (request?.input === undefined && request?.instructions != null)) &&
    ['prompt', 'previous_response_id', 'conversation', 'agent', 'session'].every(k => request[k] == null);
}

function queuedSettings(request, snapshot, id) {
  // Only a separately trusted, pre-upgrade queued receipt can pin the old default.
  if (!object(snapshot) || typeof id !== 'string' || !/^resp_[A-Za-z0-9_-]{1,123}$/.test(id) ||
      snapshot.id !== id || snapshot.object !== 'response' || snapshot.status !== 'queued' ||
      !Array.isArray(snapshot.output) || snapshot.output.length || snapshot.background !== true ||
      snapshot.store !== true || snapshot.reasoning?.effort !== 'xhigh' ||
      request.background !== true || request.store === false || !creationSource(request) ||
      request.agent != null || request.session != null ||
      snapshot.completed_at != null || snapshot.error != null || snapshot.incomplete_details != null ||
      request.reasoning?.effort != null || !nonempty(snapshot.model) ||
      (request.model !== undefined && request.model !== snapshot.model) ||
      !validSequence(snapshot.created_at) || !Number.isInteger(snapshot.max_output_tokens) ||
      snapshot.max_output_tokens < 1 || snapshot.max_output_tokens > 2147483647 ||
      (request.max_output_tokens != null && request.max_output_tokens !== snapshot.max_output_tokens)) {
    throw new ResponseStreamProtocolError('Invalid legacy queued Response', id);
  }
  checkOperation(snapshot, operationSettings(request, id, true), id, true);
  return {'reasoning.effort':'xhigh', id, created_at:snapshot.created_at,
    model:snapshot.model, max_output_tokens:snapshot.max_output_tokens};
}

function nativeDefaults(request, id, legacyQueue) {
  const queued = legacyQueue == null ? {} : queuedSettings(request, legacyQueue, id);
  if (!creationSource(request)) return {};
  // ResponsesExecution reports the local scheduler's actual tier. The
  // maximum output budget varies with the deployment and client quota.
  const defaults = {service_tier:'default'};
  if (request.agent != null || request.session != null) return defaults;
  // PromptRegistry replaces whole fields, including explicit nulls.
  const supplied = key => request.prompt == null || request[key] !== undefined;
  for (const [key, value] of Object.entries({temperature:1, top_p:1, instructions:null, truncation:'disabled'})) {
    if (supplied(key) && request[key] == null) defaults[key] = value;
  }
  if (supplied('reasoning')) {
    const options = {effort:'medium', context:'all_turns', mode:'standard', summary:null};
    for (const [key, value] of Object.entries(options)) {
      if (key === 'summary' && request.reasoning?.generate_summary != null) continue;
      if (request.reasoning?.[key] == null) defaults['reasoning.'+key] = value;
    }
  }
  if (supplied('text')) {
    if (request.text?.verbosity == null) defaults['text.verbosity'] = 'medium';
    if (request.text?.format == null) defaults['text.format'] = {type:'text'};
  }
  return {...defaults, ...queued};
}

function checkNativeDefaults(resource, defaults, id) {
  // A projected tool receipt can have a timestamp without generation settings.
  if (!defaults || (!Object.hasOwn(defaults, 'id') && (!Object.hasOwn(resource, 'created_at') ||
      (!Object.hasOwn(resource, 'model') && !Object.hasOwn(resource, 'max_output_tokens'))))) return;
  for (const [path, expected] of Object.entries(defaults)) {
    const [key, field] = path.split('.');
    const target = field ? resource[key] : resource;
    const name = field ?? key;
    if (!object(target) || !Object.hasOwn(target, name)) {
      throw new ResponseStreamProtocolError('Missing native Response setting: ' + path, id);
    }
    if (!isDeepStrictEqual(target[name], expected)) {
      throw new ResponseStreamProtocolError('Response differs from native default: ' + path, id);
    }
  }
}

const localHistoryKeys = ['program_dispatches','programDispatches','tool_history','toolHistory',
  'referenced_items','referencedItems','followup_prompt_items','followupPromptItems',
  'prompt_version','promptVersion','parent_prompt_version','parentPromptVersion',
  'parent_mcp_approval_requests','parentMcpApprovalRequests',
  'followup_prompt_version','followupPromptVersion',
  'partial_append','partialAppend','confirmed_appends','confirmedAppends','confirmed_call_ids','confirmedCallIds',
  'submission_targets','submissionTargets','call_ids','stored_items','resolved_items'];

const registeredKeys = [...generationSettings, 'model', 'truncation', 'reasoning',
  'moderation', 'prompt_cache_options', 'prompt_cache_key', 'prompt_cache_retention',
  'context_management', 'access_programs'];

const accessPrograms = ['standard','daybreak_blue','daybreak_red'];

function cacheSelection(request, id, complete = false) {
  // Omitted settings on a partial request or unexpanded prompt remain unknown.
  const {prompt_cache_key:key, prompt_cache_retention:retention} = request;
  if ((key != null && key !== '' && (!shortText(key,2048) || [...key].length > 512)) ||
      (retention != null && !['in-memory','in_memory','24h'].includes(retention))) {
    throw new ResponseStreamProtocolError('Invalid prompt cache key or retention', id);
  }
  const cache = request.prompt_cache_options;
  if (cache !== undefined && (!object(cache) || Object.keys(cache).some(k =>
      cache[k] !== undefined && !['mode','ttl','prewarm','comparison_response_id'].includes(k)) ||
      (cache.mode !== undefined && !['implicit','explicit'].includes(cache.mode)) ||
      (cache.ttl !== undefined && !['30m','12h'].includes(cache.ttl)) ||
      (cache.prewarm !== undefined && typeof cache.prewarm !== 'boolean') ||
      (cache.comparison_response_id != null && !applicationId(cache.comparison_response_id)))) {
    throw new ResponseStreamProtocolError('Invalid prompt cache options', id);
  }
  const result = {};
  if (complete || key !== undefined) result.key = key ?? null;
  if (complete || retention !== undefined) {
    result.retention = retention === '24h' ? '24h' : 'in_memory';
    result.explicitRetention = retention !== undefined;
  }
  if (complete || cache !== undefined) {
    // PublicPromptCacheOptions never echoes the execution-only prewarm flag.
    result.cacheExplicit = cache !== undefined;
    const {mode='implicit',ttl='30m',comparison_response_id} = cache ?? {};
    result.cache = {mode,ttl};
    if (comparison_response_id != null) result.cache.comparison_response_id = comparison_response_id;
  }
  return result;
}

function registeredSelection(request, id, complete = false) {
  // Local constraints only. The server determines the actual access policy.
  const result = cacheSelection(request, id, complete);
  const invalid = new ResponseStreamProtocolError('Invalid registered access or context settings', id);
  const {access_programs:access={}, context_management:context} = request;
  if (!keys(access,[]) && !(keys(access,['cyber']) && accessPrograms.includes(access.cyber))) throw invalid;
  // Compaction is pinned in the cursor and has no public response field.
  if (context != null) {
    if (!Array.isArray(context) || context.length > 1) throw invalid;
    for (const row of context) {
      if (!object(row) || row.type !== 'compaction' ||
          Object.keys(row).some(k => !['type','compact_threshold'].includes(k))) throw invalid;
      const n = row.compact_threshold;
      if (n != null && (!Number.isInteger(n) || n < 1 || n > 2147483647)) throw invalid;
    }
  }
  if (complete || request.access_programs !== undefined) result.access = access.cyber ?? null;
  return result;
}

function checkSelection(resource, id, policy, native) {
  const settings = policy.selection;
  if (!settings) return null;
  // Missing timestamps cannot turn a stored response into an ID notification.
  const modern = Object.hasOwn(resource,'prompt_cache_options');
  const retained = Object.hasOwn(resource,'prompt_cache_retention');
  native ||= modern || retained || ['store','usage','completed_at'].some(key => Object.hasOwn(resource,key));
  // Early Responses snapshots omitted both public cache fields.
  const requireCache = native || carriesOutput(resource);
  if (settings.cache && (modern || (requireCache && (settings.cacheExplicit || retained))) &&
      !isDeepStrictEqual(resource.prompt_cache_options, settings.cache)) {
    throw new ResponseStreamProtocolError('Response cache settings differ from prompt', id);
  }
  if (Object.hasOwn(settings,'key') && (requireCache || Object.hasOwn(resource,'prompt_cache_key')) &&
      (resource.prompt_cache_key ?? null) !== settings.key) {
    throw new ResponseStreamProtocolError('Response cache key differs from prompt', id);
  }
  if (settings.retention && (retained || (requireCache && (modern || settings.explicitRetention)))) {
    const value = resource.prompt_cache_retention;
    if ((value === 'in-memory' ? 'in_memory' : value) !== settings.retention) {
      throw new ResponseStreamProtocolError('Response cache retention differs from prompt', id);
    }
  }
  const hasAccess = Object.hasOwn(resource,'access_programs'), hasReceipt = Object.hasOwn(resource,'q4t_access_program');
  if (!Object.hasOwn(settings,'access') || !(native || hasAccess || hasReceipt)) return null;
  const invalid = new ResponseStreamProtocolError('Response access selection differs from prompt', id);
  const selection = resource.access_programs;
  // The cursor records this selection with the public tool choice.
  if (!hasAccess || !Object.hasOwn(resource,'tool_choice') || resource.tool_choice === undefined ||
      (selection !== null && !(keys(selection,['cyber']) &&
      accessPrograms.includes(selection.cyber)))) throw invalid;
  const actual = selection?.cyber ?? null;
  // Default standard access is returned as null. Explicit standard is echoed.
  if (settings.access === null ? actual === 'standard' : settings.access !== actual) throw invalid;
  const specialized = actual !== null && actual !== 'standard';
  const receipt = resource.q4t_access_program;
  if (hasReceipt) {
    const treatment = specialized ? 'operator_system_instructions' : 'standard';
    // The public request model can be an alias of the configured backend.
    if (!keys(receipt,['authority','policy_sha256','backend_model','treatment']) ||
        receipt.authority !== 'q4t-local' || receipt.treatment !== treatment ||
        !shortText(receipt.backend_model,256) || /[\x00-\x20\x7f]/u.test(receipt.backend_model) ||
        typeof receipt.policy_sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(receipt.policy_sha256)) throw invalid;
  } else if (specialized) throw invalid;
  return actual !== null || hasReceipt ? [actual,receipt ?? null] : null;
}


function registeredOptions(request, version, id) {
  if (version == null) return [{},null];
  const [prefix,source] = renderRegisteredTemplate(request,version.definition,id,true);
  const settings = {};
  for (const key of registeredKeys) if (source[key] !== undefined) settings[key] = source[key];
  // Registration validates the template before any explicit replacement.
  inferenceSettings(settings, id);
  reviewPolicy(settings, id);
  registeredSelection(settings, id);
  if (Object.hasOwn(version.definition,'variables')) {
    // A partial record cannot prove omission. Never guess the deployed model or quota.
    for (const key of ['instructions','top_p','temperature','reasoning','truncation']) {
      if (settings[key] === undefined) settings[key] = null;
    }
  }
  for (const key of registeredKeys) if (request[key] !== undefined) delete settings[key];
  return [settings, Object.hasOwn(version.definition,'variables') ? prefix : null];
}

function checkInputMessage(row, id, {rendered = false, projected = false} = {}) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid submitted Responses message', id); };
  const shape = agentHistoryRow(row) ? compactAgentShapes.message : appendMessageShape;
  if (!conversationShape(row,shape) || (row.role !== 'assistant' && row.phase != null) ||
      (Object.hasOwn(row,'id') && !applicationId(row.id))) invalid();
  if (typeof row.content === 'string') return;
  // The renderer has already checked literal and variable media sources.
  if (!rendered) {
    for (const part of row.content) {
      if (!object(part)) invalid();
      const mask = projected && part.image_url == null;
      if (['input_image','input_file'].includes(part.type) && !referenceMedia(part,mask)) invalid();
    }
  }
  if (row.role === 'assistant') compactAnnotations(row.content,id);
}

function visibleItemId(row) {
  return row?.id ?? (row?.type === 'compaction' ? compactionId(row) : null);
}

function messageIds(rows, id, history) {
  // Item IDs share one namespace after expansion. Call IDs and legacy
  // result aliases have their own checks in the call reader.
  const seen = new Map();
  for (const row of rows) {
    const key = visibleItemId(row);
    if (typeof key !== 'string') continue;
    const message = row.type === 'message' || (row.type == null && Object.hasOwn(row,'role'));
    if (seen.has(key) && (message || seen.get(key))) {
      const detail = history != null ? ' in local tool history' : '';
      throw new ResponseStreamProtocolError('Repeated Responses message ID' + detail, id);
    }
    seen.set(key,message);
  }
}

// The caller checked the part union. Only message images can hide a
// source URL on a public page. A function or custom tool retains it.
function validResultMedia(output, functionInput = false) {
  return typeof output === 'string' || output.every(part =>
    !['input_image','input_file'].includes(part.type) || referenceMedia(part, false, functionInput));
}

function checkResultContent(output, type, id, {strict = false, program = false} = {}) {
  // Conversation appends and returned results use the stricter union.
  // A Responses follow-up with a conversation still uses the input union.
  const functionInput = type === 'function_call_output' && !strict;
  const shape = functionInput ? functionResultShape : conversationNodes[conversationShapes[type]].properties.output;
  if (!conversationShape(output, shape) || !storedToolJson(output) || !validResultMedia(output, functionInput)) {
    const reason = program ? 'Invalid program child result' : 'Invalid tool result content';
    throw new ResponseStreamProtocolError(reason, id);
  }
}

function checkInputResult(item, id, retained) {
  if (item.type === 'computer_call_output') {
    // A previously read screenshot can be projected to its type alone.
    if (!screenshotSource(item.output, retained))
      throw new ResponseStreamProtocolError('Invalid historical tool result screenshot', id);
  } else if (['function_call_output','custom_tool_call_output'].includes(item.type)) {
    checkResultContent(item.output, item.type, id, {program: item.caller?.type === 'program'});
  }
}

function submittedParts(request, id, history) {
  // Only check submitted parts. Retain arbitrary tool text and keep
  // projected message URLs separate from tool result sources.
  // Only PromptRegistry converts a null tail to no additional items.
  const rows = request.input;
  if (rows === undefined || typeof rows === 'string' || (rows === null && request.prompt != null)) return;
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid submitted Responses message', id); };
  if (rows === null && history != null)
    throw new ResponseStreamProtocolError('Invalid input for local tool history', id);
  if (!Array.isArray(rows) || rows.length > 4096) invalid();
  messageIds(rows,id,history);
  for (const row of rows) {
    if (!object(row)) invalid();
    const message = row.type === 'message' || (Object.hasOwn(row,'role') && row.type !== 'additional_tools') ||
      (row.type == null && Object.hasOwn(row,'content'));
    if (!message) {
      if (row.type == null && !Object.hasOwn(row,'id')) invalid();
      checkInputResult(row, id, false);
      continue;
    }
    checkInputMessage(row,id);
  }
}

// Shared with the input-page verifier. Only scan the template, never values,
// resolved references, previous generated text or historical tool payloads.
export function renderRegisteredTemplate(request, definition, id, partial = false) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid registered prompt template', id); };
  const settings = {...definition.request};
  const legacy = partial && !Object.hasOwn(definition,'variables');
  const types = legacy ? {} : definition.variables, variables = legacy ? {} : (request.prompt.variables ?? {});
  if (!object(types) || !object(variables) || Object.keys(types).length > 64 ||
      Object.keys(types).length !== Object.keys(variables).length) invalid();

  function size(value) {
    try {
      return Buffer.byteLength(JSON.stringify(value, (_, field) => {
        if (typeof field === 'string' && /[\uD800-\uDFFF]/u.test(field)) invalid();
        return field;
      }));
    } catch { invalid(); }
  }

  function checkPart(part) {
    if (!conversationShape({role:'user',content:[part]},appendMessageShape) ||
        (['input_image','input_file'].includes(part.type) && !referenceMedia(part,false))) invalid();
  }

  for (const [name,kind] of Object.entries(types)) {
    if (!Object.hasOwn(variables,name) || !shortText(name,64) || /[\x00-\x20\x7f{}]/.test(name)) invalid();
    const value = variables[name];
    if (kind === 'string') {
      if (typeof value !== 'string') invalid();
    } else {
      if (!['input_text','input_image','input_file'].includes(kind) || value?.type !== kind) invalid();
      checkPart(value);
    }
  }
  if (size(variables) > (96 << 20)) invalid();

  // Charge each occurrence but serialize each bound value only once per
  // budget. The final expanded request also includes the enclosing fields.
  const bound = 192 << 20, used = new Map();
  let remaining = bound;
  function expand(text) {
    if (typeof text !== 'string') invalid();
    const parts = [];
    function append(value, name) {
      let entry = used.get(name);
      if (!entry) {
        const part = typeof value === 'string' ? {type:'input_text',text:value} : value;
        entry = {part,width:size(part)};
        if (name !== undefined) used.set(name,entry);
      }
      remaining -= entry.width;
      if (remaining < 0 || parts.length >= 1024) invalid();
      parts.push(entry);
    }
    let start = 0;
    while (start < text.length) {
      const opening = text.indexOf('{{',start);
      if (opening < 0) { append(text.slice(start)); break; }
      if (opening > start) append(text.slice(start,opening));
      const closing = text.indexOf('}}',opening+2);
      if (closing < 0) invalid();
      let left = opening+2, right = closing;
      while (left < right && text[left] === ' ') ++left;
      while (right > left && text[right-1] === ' ') --right;
      const name = text.slice(left,right);
      if (!Object.hasOwn(types,name)) invalid();
      append(variables[name],name);
      start = closing+2;
    }
    if (!parts.length) append('');
    return parts;
  }

  const skeleton = {...settings};
  let extra = 0;
  if (settings.instructions != null) {
    const rendered = expand(settings.instructions), overhead = size({type:'input_text',text:''});
    skeleton.instructions = '';
    let chars = 0;
    for (const entry of rendered) {
      const {part,width} = entry;
      if (part.type !== 'input_text' || Object.hasOwn(part,'prompt_cache_breakpoint')) invalid();
      extra += width - overhead;
      if (request.instructions === undefined) {
        chars += entry.chars ??= codePoints(part.text);
        if (chars > (16 << 20)) invalid();
      }
    }
    if (request.instructions === undefined) settings.instructions = rendered.map(e => e.part.text).join('');
  }
  const items = typeof settings.input === 'string' ? [{role:'user',content:settings.input}] : (settings.input ?? []);
  if (settings.input != null) skeleton.input = [];
  if (!Array.isArray(items) || items.length > 512) invalid();
  const prefix = [];
  for (const row of items) {
    if (!object(row)) invalid();
    if (prefix.length) extra++; // comma
    if (itemReference(row) || registeredLiteral(row.type) || row.type === 'additional_tools') {
      if (itemReference(row) && (!applicationId(row.id) || Object.keys(row).some(k => !['id','type'].includes(k)))) invalid();
      if (row.type === 'additional_tools' && (row.role !== 'developer' ||
          Object.keys(row).some(k => !['type','id','role','tools'].includes(k)))) invalid();
      extra += size(row);
      prefix.push(row);
      continue;
    }
    const content = typeof row.content === 'string' ? [{type:'input_text',text:row.content}] : row.content;
    if ((row.type !== undefined && row.type !== 'message') || !Array.isArray(content)) invalid();
    const parts = [];
    extra += size({...row,content:[]});
    for (const part of content) {
      if (!object(part)) invalid();
      let expanded;
      if (part.type === 'input_text') {
        checkPart(part); // Extra fields must not disappear during substitution.
        expanded = expand(part.text);
        if (Object.hasOwn(part,'prompt_cache_breakpoint')) {
          const {part:last,width} = expanded.at(-1), boundary = part.prompt_cache_breakpoint;
          if (Object.hasOwn(last,'prompt_cache_breakpoint')) {
            if (!isDeepStrictEqual(last.prompt_cache_breakpoint,boundary)) invalid();
          } else {
            expanded[expanded.length-1] = {part:{...last,prompt_cache_breakpoint:boundary},
              width:width+size({prompt_cache_breakpoint:boundary})-1};
          }
        }
      } else {
        if (['input_image','input_file'].includes(part.type)) checkPart(part);
        expanded = [{part,width:size(part)}];
      }
      if (parts.length + expanded.length > 1024) invalid();
      for (const entry of expanded) {
        extra += entry.width + (parts.length ? 1 : 0);
        parts.push(entry.part);
      }
    }
    const message = {...row,content:parts};
    checkInputMessage(message,id,{rendered:true});
    prefix.push(message);
  }
  if (used.size !== Object.keys(types).length || extra + size(skeleton) > bound) invalid();
  return [prefix,settings];
}

function withPromptText(request, version) {
  // PromptRegistry replaces the entire option. Never edit the replay body.
  if (version == null || request?.text !== undefined) return request;
  const {request:settings,variables} = version.definition;
  if (settings.text !== undefined) return {...request,text:settings.text};
  // A partial score record cannot prove native text defaults.
  return object(variables) ? {...request,text:{}} : request;
}

function checkPromptText(text, id, active) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid registered text settings', id); };
  if (!object(text) || Object.keys(text).some(k => !['format','verbosity'].includes(k)) ||
      (text.verbosity != null && !['low','medium','high'].includes(text.verbosity))) invalid();
  const fmt = text.format;
  if (fmt === undefined) return;
  if (!object(fmt)) invalid();
  if (['text','json_object'].includes(fmt.type)) {
    if (Object.keys(fmt).length !== 1) invalid();
    return;
  }
  if (fmt.type !== 'json_schema' || Object.keys(fmt).some(k =>
      !['type','name','schema','strict','description'].includes(k)) || !toolName(fmt.name) ||
      !object(fmt.schema) || (fmt.strict != null && typeof fmt.strict !== 'boolean') ||
      (fmt.description !== undefined && typeof fmt.description !== 'string')) invalid();
  // Registration checks the envelope. Only the expanded request resolves references.
  if (active) answerFormat({text},id);
}

function requestContext(request, id, cursor, history, proposals, stored = false, legacyQueue, promptVersion) {
  request ??= {};
  if (localHistoryKeys.some(k => Object.hasOwn(request, k))) {
    throw new ResponseStreamProtocolError('Local history in posted request', id);
  }
  // With a reference, preserve partial options unless the SDK request also supplies its model.
  const fresh = freshInput(request);
  const complete = stored || fresh || legacyQueue != null || promptVersion != null ||
    (request.model != null && creationSource(request));
  const profile = promptScores(request, promptVersion, id);
  // The local catalog belongs in the checkpoint, never in the submitted JSON.
  const catalog = promptCatalog(promptVersion, id);
  let effective = withPromptText(request,promptVersion);
  if (promptVersion?.definition.request.text !== undefined) {
    checkPromptText(promptVersion.definition.request.text,id,effective !== request);
  }
  // Keep explicit and inherited options distinct, including at the first event.
  const [inherited,prefix] = registeredOptions(request,promptVersion,id);
  if (effective !== request && Object.keys(effective.text).length) inherited.text = effective.text;
  const pinProfile = Object.keys(inherited).length ? [...profile,inherited] : profile;
  if (pinProfile !== profile) effective = {...effective,...inherited};
  const expected = { toolPolicy: toolPolicy(request, id, cursor, history, proposals, complete, pinProfile, catalog),
    operation: operationSettings(request, id, complete, prefix, history, effective),
    ...inferenceSettings(effective, id) };
  const seen = cursor?._progressIdentity?.image;
  if (seen != null) {
    if (!expected.operation.image.includes(seen))
      throw new ResponseStreamProtocolError('Changed image policy on resume', id);
    expected.operation.image = [seen];
  }
  submittedParts(request,id,history);
  request = effective;
  const registered = promptVersion?.definition.variables !== undefined;
  expected.toolPolicy.review = reviewPolicy(request,id,registered);
  if (promptVersion != null) expected.toolPolicy.selection = registeredSelection(request,id,registered);
  if (registered) expected.toolPolicy.mayPrewarm = false;
  // Input-only item projections can carry unrelated server limits.
  expected.toolPolicy.projectedLimits = stored || (fresh && (request.input === undefined || request.model != null));
  expected.toolPolicy.localBudget = !stored;
  if (complete) expected.nativeDefaults = nativeDefaults(request, id, legacyQueue);
  const pinned = cursor?._prompt;
  const pinnedText = cursor?._text;
  const text = textSignature(request.text, id);
  if (pinnedText && !isDeepStrictEqual(text, pinnedText)) {
    throw new ResponseStreamProtocolError('Request text settings changed on resume', id);
  }
  if (text) expected.text = text;
  if (complete || Object.hasOwn(request, 'prompt') || Object.hasOwn(request, 'input')) {
    expected.prompt = promptSignature(request.prompt, id, false);
    if (profile != null) {
      expected.prompt = Object.freeze({...expected.prompt, version:profile[0]});
      expected.promptScores = profile;
    }
  }
  if (pinned !== undefined) {
    matchPrompt(expected.prompt, pinned, id);
    expected.prompt = pinned;
  }
  if (Object.hasOwn(request, 'model')) {
    expected.model = request.model;
  }
  if (complete || ['input', 'previous_response_id', 'conversation'].some(key => Object.hasOwn(request, key))) {
    const previous = request.previous_response_id ?? null;
    const ref = request.conversation;
    const conversation = ref == null || typeof ref === 'string' ? ref : ref.id;
    if ((previous != null && (!nonempty(previous) || ref != null)) ||
        (ref != null && !nonempty(conversation))) {
      throw new ResponseStreamProtocolError('Invalid request context', id);
    }
    expected.previous_response_id = previous;
    expected.conversation = conversation ?? null;
  }
  // This is a retained full resource, never an ID-only notification.
  if (legacyQueue != null) checkContext(legacyQueue, id, expected);
  return expected;
}

function messagePhase(item, id) {
  if (item.phase != null && !['commentary', 'final_answer'].includes(item.phase)) {
    throw new ResponseStreamProtocolError('Invalid assistant message phase', id);
  }
  return item.phase;
}

function refusalMarker(part) {
  return part?.type === 'refusal' || (part != null && Object.hasOwn(part, 'refusal'));
}

function progressMarker(item) {
  // Legacy projections can carry a message marker, never a refusal.
  return (item?.type === 'message' || (item?.type == null && item?.phase == null)) &&
    (item?.content == null || (Array.isArray(item.content) && !item.content.some(refusalMarker)));
}

function checkContext(resource, id, context, snapshot = false, history) {
  if ((snapshot || resource.status !== 'completed') && Object.hasOwn(resource, 'q4t_audio')) {
    throw new ResponseStreamProtocolError('Unexpected speech receipt before completion', id);
  }
  // A pending GET can expose partial work. SSE lifecycle events precede it.
  if (snapshot && (resource.output_text ||
      (Array.isArray(resource.output) && resource.output.length &&
       (Object.hasOwn(resource, 'created_at') || resource.object === 'response' ||
        !resource.output.every(progressMarker))))) {
    throw new ResponseStreamProtocolError('Output in response progress event', id);
  }
  if ((Object.hasOwn(resource, 'created_at') && !Number.isFinite(resource.created_at)) ||
      (resource.completed_at != null && !Number.isFinite(resource.completed_at))) {
    throw new ResponseStreamProtocolError('Invalid response timestamp', id);
  }
  if (resource.status === 'completed' && Object.hasOwn(resource, 'output') && !Array.isArray(resource.output)) {
    throw new ResponseStreamProtocolError('Invalid response output', id);
  }
  if (Array.isArray(resource.output)) {
    if (resource.output.length > 512) {
      throw new ResponseStreamProtocolError('Response output limit exceeded', id);
    }
    // A bare stream notification may carry only untyped diagnostic
    // fragments. It cannot authorize dispatch or a structured answer.
    const checkItems = (snapshot || resource.status === 'completed') &&
      (resource.object === 'response' || resource.output.some(item => item?.type != null));
    const seen = new Set();
    const results = new Set();
    const outstanding = new Set();
    const localAliases = new Set(history?.localAliases);
    const running = history && ['queued', 'in_progress'].includes(resource.status);
    let compacted = false;
    for (const item of resource.output) {
      if ((checkItems && otherOutput(item, id) && resource.status === 'completed') ||
          (!snapshot && returnedClientResult(item))) {
        checkOtherOutput(item, id);
        if (item.type === 'compaction') {
          if (compacted || !item.encrypted_content || Object.hasOwn(item, 'status')) {
            throw new ResponseStreamProtocolError('Invalid completed compaction', id);
          }
          compacted = true;
        }
        if (clientResults.includes(item.type)) {
          const field = item.type === 'mcp_approval_response' ? 'approval_request_id' : 'call_id';
          const key = item[field];
          // A projected function result may omit its owner, never empty it.
          if (Object.hasOwn(item, field) && !clientKey(item.type, key)) {
            throw new ResponseStreamProtocolError('Invalid client result ID', id);
          }
          if (results.has(key)) throw new ResponseStreamProtocolError('Duplicate client result', id);
          results.add(key);
        }
      }
      if ((checkItems && awaitsClient(item)) || (running && visibleClientId(item))) {
        const key = item.type === 'mcp_approval_request' ? item.id : item.call_id;
        if (item.type === 'computer_call' && (!clientKey(item.type, key) || !applicationId(item.id))) {
          throw new ResponseStreamProtocolError('Invalid computer call ID', id);
        }
        if (outstanding.has(key)) throw new ResponseStreamProtocolError('Duplicate client call ID', id);
        // An MCP approval ID is also the item ID, even for an unresolved reference.
        if ((callTypes.includes(item.type) || item.type === 'computer_call') && history?.priorIds.has(item.id)) {
          throw new ResponseStreamProtocolError('Client item ID already in history',id);
        }
        if (history?.owners.has(key) || (item.type === 'mcp_approval_request' && history?.priorIds.has(key))) {
          throw new ResponseStreamProtocolError('Client call ID already in history', id);
        }
        if (item.type === 'local_shell_call') {
          // LocalShellHistory registers both at once. A single command
          // may use the same value for both identifiers.
          if (localAliases.has(item.id) || localAliases.has(key)) {
            throw new ResponseStreamProtocolError('Repeated local shell identity', id);
          }
          localAliases.add(item.id);
          localAliases.add(key);
        }
        outstanding.add(key);
      }
      if (['message','reasoning'].includes(item?.type) && Object.hasOwn(item, 'id') && !shortText(item.id, 1024)) {
        throw new ResponseStreamProtocolError('Invalid message ID', id);
      }
      if (typeof item?.id === 'string') {
        if (seen.has(item.id)) throw new ResponseStreamProtocolError('Duplicate output item ID', id);
        seen.add(item.id);
      }
      if (item?.type === 'message') messagePhase(item, id);
    }
    // A client handoff cannot authorize work already reported as performed.
    if (outstanding.size && [...results].some(key => !key || outstanding.has(key))) {
      throw new ResponseStreamProtocolError('Client action conflicts with result', id);
    }
  }
  if (!snapshot || Object.hasOwn(resource, 'prompt') || Object.hasOwn(resource, 'created_at')) {
    const actual = promptSignature(resource.prompt, id, true);
    matchPrompt(context.prompt, actual, id);
    context.prompt = actual;
  }
  for (const [key, value] of Object.entries(context)) {
    if (key === 'prompt') continue;
    if (key === 'promptScores') {
      checkPromptTop(resource, value, id);
      continue;
    }
    if (key === 'nativeDefaults') {
      checkNativeDefaults(resource, value, id);
      continue;
    }
    if (key === 'toolPolicy') {
      checkToolPolicy(resource, id, value);
      continue;
    }
    if (key === 'operation') {
      checkOperation(resource, value, id);
      continue;
    }
    if (key === 'text') {
      if ((Object.hasOwn(resource, key) || Object.hasOwn(resource, 'created_at')) &&
          !isDeepStrictEqual(textSignature(resource.text, id, value), value)) {
        throw new ResponseStreamProtocolError('Response format differs from request', id);
      }
      continue;
    }
    if (key === 'generation') {
      checkGenerationSettings(resource, value, id, snapshot);
      continue;
    }
    if (key === 'reasoning' || key === 'truncation') {
      if (snapshot && !Object.hasOwn(resource, key) && !Object.hasOwn(resource, 'created_at')) continue;
      const observed = resource[key];
      if (key === 'reasoning') {
        if (!object(observed) || Object.entries(value).some(([k, v]) => !Object.hasOwn(observed, k) || observed[k] !== v)) {
          throw new ResponseStreamProtocolError('Response reasoning differs from request', id);
        }
      } else if (observed !== value) {
        throw new ResponseStreamProtocolError('Response truncation differs from request', id);
      }
      continue;
    }
    checkContextField(resource, id, key, value, snapshot);
  }
}

function checkContextField(resource, id, key, value, snapshot) {
  // Progress notifications can be projections containing only the ID.
  if (snapshot && !Object.hasOwn(resource, key)) return;
  let observed = resource[key] ?? null;
  if (key === 'conversation' && observed !== null) {
    observed = observed.id;
    if (observed == null) throw new ResponseStreamProtocolError('Invalid response conversation', id);
  }
  if (observed !== value) throw new ResponseStreamProtocolError('Response context differs from request', id);
}

function checkToolUsage(resource, id) {
  // Billed web requests are independent of visible search actions. Missing
  // cache data is unknown and must stay absent in the returned resource.
  if (!Object.hasOwn(resource, 'tool_usage')) return;
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid hosted tool usage', id); };
  const report = resource.tool_usage;
  if (!keys(report, ['image_gen', 'web_search']) || !keys(report.web_search, ['num_requests']) ||
      !validSequence(report.web_search.num_requests)) invalid();
  const image = report.image_gen;
  const required = ['input_tokens', 'input_tokens_details', 'output_tokens', 'total_tokens'];
  const optional = ['cached_tokens', 'cached_tokens_details', 'output_tokens_details'];
  if (!object(image) || !keys(image, [...required, ...optional.filter(k => Object.hasOwn(image, k))])) invalid();

  function split(row, prefix = '') {
    const names = [prefix + 'text_tokens', prefix + 'image_tokens'];
    if (!keys(row, names) || !names.every(k => validSequence(row[k]))) invalid();
    return names.map(k => row[k]);
  }

  const { input_tokens: inputs, output_tokens: outputs, total_tokens: total } = image;
  const [text, images] = split(image.input_tokens_details);
  if (![inputs, outputs, total].every(validSequence) || text + images !== inputs ||
      inputs + outputs !== total) invalid();
  if (Object.hasOwn(image, 'output_tokens_details')) {
    const [ot, oi] = split(image.output_tokens_details);
    if (ot + oi !== outputs) invalid();
  }
  const cached = Object.hasOwn(image, 'cached_tokens');
  if (cached && (!validSequence(image.cached_tokens) || image.cached_tokens > inputs)) invalid();
  if (Object.hasOwn(image, 'cached_tokens_details')) {
    const [ct, ci] = split(image.cached_tokens_details, 'cached_');
    if (ct > text || ci > images || (cached && ct + ci !== image.cached_tokens)) invalid();
  }
}

function checkUsage(resource, id) {
  checkToolUsage(resource, id);
  const usage = resource.usage;
  const cacheOptions = Object.hasOwn(resource, 'prompt_cache_options') ||
    Object.hasOwn(resource, 'prompt_cache_retention');
  if (usage == null) {
    // Keep ID/item projections and active or cancelled resources readable.
    if (['completed', 'incomplete'].includes(resource.status) &&
        (cacheOptions || ['usage', 'created_at', 'completed_at'].some(k => Object.hasOwn(resource, k)))) {
      throw new ResponseStreamProtocolError('Missing response usage', id);
    }
    return;
  }
  const { input_tokens: inputs, output_tokens: outputs, total_tokens: total,
    input_tokens_details: details } = usage;
  const cached = details?.cached_tokens;
  const reasoning = usage.output_tokens_details?.reasoning_tokens;
  if (![inputs, outputs, total, cached, reasoning].every(validSequence) ||
      total !== inputs + outputs || cached > inputs || reasoning > outputs) {
    throw new ResponseStreamProtocolError('Inconsistent response usage', id);
  }
  // Older SDK wire without cache controls reports only cached_tokens.
  if (cacheOptions || Object.hasOwn(details, 'cache_write_tokens')) {
    const written = details.cache_write_tokens;
    if (!validSequence(written) || written > inputs - cached) {
      throw new ResponseStreamProtocolError('Invalid response cache writes', id);
    }
  }
}

function reviewPolicy(request, id, registered = false) {
  if (request == null) return null;
  if (!object(request)) throw new ResponseStreamProtocolError('Expected the original request options', id);
  const extra = (value, allowed) => Object.keys(value).some(k => value[k] !== undefined && !allowed.includes(k));
  const options = request.moderation;
  // An incomplete projection cannot prove a policy was disabled.
  if (options == null) return registered || options === null ? false : null;
  if (!object(options) || extra(options,['model','policy']) || !shortText(options.model,256) ||
      /[\x00-\x20\x7f]/.test(options.model) ||
      (options.policy != null && (!object(options.policy) || extra(options.policy,['input','output'])))) {
    throw new ResponseStreamProtocolError('Invalid moderation policy', id);
  }
  // Copy only the original decision modes before the first await.
  const policy = { prewarm: request.prompt_cache_options?.prewarm === true };
  for (const direction of ['input', 'output']) {
    const rule = options.policy?.[direction];
    const mode = rule == null ? 'score' : rule.mode;
    if ((rule != null && (!object(rule) || extra(rule,['mode']))) || !['score', 'block'].includes(mode)) {
      throw new ResponseStreamProtocolError('Invalid moderation mode', id);
    }
    policy[direction] = mode;
  }
  return policy;
}

function validReport(value) {
  if (value?.type === 'error') {
    return keys(value, ['type', 'code', 'message']) &&
      shortText(value.code, 128) && shortText(value.message, 1024);
  }
  if (value?.type !== 'moderation_result' || typeof value.model !== 'string' || !value.model ||
      !keys(value, ['type', 'model', 'categories', 'category_scores', 'category_applied_input_types', 'flagged'])) {
    return false;
  }
  const { categories: flags, category_scores: scores, category_applied_input_types: applied } = value;
  if (![flags, scores, applied].every(map => keys(map, categories))) return false;
  for (const name of categories) {
    const flag = flags[name], score = scores[name], types = applied[name];
    if (typeof flag !== 'boolean' || !Number.isFinite(score) || score < 0 || score > 1 ||
        !Array.isArray(types) || types.length > 2 || types.some(t => !['text', 'image'].includes(t)) ||
        new Set(types).size !== types.length || (types.includes('image') && textOnly.has(name)) ||
        (!types.length && (flag || score !== 0))) return false;
  }
  return value.flagged === Object.values(flags).some(Boolean);
}

function review(resource, policy, id, sawOutput) {
  const { moderation: reports, q4t_moderation_usage: cost, status } = resource;
  if (cost == null && Object.hasOwn(resource, 'q4t_moderation_usage')) {
    throw new ResponseStreamProtocolError('Null moderation usage', id);
  }
  if (reports == null && cost == null) {
    if (policy && ['completed', 'incomplete'].includes(status)) {
      throw new ResponseStreamProtocolError('Missing requested moderation receipt', id);
    }
    return resource;
  }
  if (policy === false) throw new ResponseStreamProtocolError('Unexpected moderation receipt', id);
  if (!keys(reports, ['input', 'output']) || !Object.values(reports).every(validReport)) {
    throw new ResponseStreamProtocolError('Invalid moderation reports', id);
  }
  const models = Object.values(reports).filter(r => r.type === 'moderation_result').map(r => r.model);
  if (new Set(models).size > 1 || !keys(cost, ['input_tokens', 'output_tokens', 'total_tokens', 'model_steps']) ||
      !Object.values(cost).every(validSequence) || cost.model_steps < models.length || cost.model_steps > 2 ||
      cost.input_tokens < models.length || (!cost.model_steps && cost.input_tokens !== 0) ||
      cost.output_tokens < models.length ||
      cost.output_tokens > 512 * cost.model_steps || cost.total_tokens !== cost.input_tokens + cost.output_tokens) {
    throw new ResponseStreamProtocolError('Inconsistent moderation usage or models', id);
  }
  if (status === 'failed' || status === 'cancelled') return resource;
  const filtered = resource.incomplete_details?.reason === 'content_filter';
  let blocked;
  if (policy) {
    for (const direction of ['input', 'output']) {
      const report = reports[direction];
      const skipped = direction === 'output' && (policy.prewarm || blocked === 'input');
      if (skipped !== (report.code === 'moderation_not_executed')) {
        throw new ResponseStreamProtocolError('Unexpected skipped review', id);
      }
      if (skipped || policy[direction] !== 'block') continue;
      if (report.type === 'error') throw new ResponseStreamProtocolError('Missing blocking decision', id);
      if (report.flagged) blocked = direction;
    }
    if (filtered !== Boolean(blocked)) {
      throw new ResponseStreamProtocolError('Moderation decision differs from outcome', id);
    }
  }
  if ((filtered || policy?.prewarm) && ((filtered && status !== 'incomplete') || sawOutput ||
      !Array.isArray(resource.output) || resource.output.length || resource.q4t_audio != null ||
      resource.output_text || (policy?.prewarm && resource.usage?.output_tokens !== 0) ||
      ((policy?.prewarm || blocked === 'input') && cost.model_steps > 1) ||
      (blocked === 'input' && ['input_tokens', 'output_tokens', 'total_tokens']
        .some(key => resource.usage?.[key] !== 0)))) {
    throw new ResponseStreamProtocolError('Unexpected output after moderation or prewarm', id);
  }
  return resource;
}

const audioLimit = 32 * 1024 * 1024; // ResponsesOutput::kStorageLimit

function speechText(resource, id) {
  if (!Array.isArray(resource.output)) throw new ResponseStreamProtocolError('Missing speech output items', id);
  for (let i = resource.output.length - 1; i >= 0; --i) {
    const item = resource.output[i];
    if (item?.type === 'reasoning' || item?.agent != null) continue;
    if (item?.type !== 'message' || item.role !== 'assistant') return '';
    if (!Array.isArray(item.content)) throw new ResponseStreamProtocolError('Missing speech content', id);
    return item.content.map(part => {
      if (!['output_text', 'refusal'].includes(part?.type)) return '';
      const value = part.type === 'output_text' ? part.text : part.refusal;
      if (typeof value !== 'string') throw new ResponseStreamProtocolError('Invalid speech content', id);
      return value;
    }).join('');
  }
  return '';
}

function canonicalBytes(encoded, limit, id, label = 'audio') {
  if (typeof encoded === 'string' && encoded.length && encoded.length <= limit) {
    const data = Buffer.from(encoded, 'base64');
    if (data.toString('base64') === encoded) return data;
  }
  throw new ResponseStreamProtocolError('Invalid canonical ' + label + ' data', id);
}

// A caller may enter on a suffix and/or finish via a stored GET.
function matchesSegment(observed, expected, begins, ends) {
  if (begins && ends) return observed === expected;
  if (begins) return expected.startsWith(observed);
  if (ends) return expected.endsWith(observed);
  return expected.includes(observed);
}

function pcmWindow(observed, expected) {
  // Mark Base64 quartet starts only if the first match is unaligned.
  // A second linear search also handles highly repetitive audio.
  const pos = expected.indexOf(observed);
  if (pos < 0 || pos % 4 === 0) return pos >= 0;
  function marked(value) {
    const data = Buffer.from(value, 'ascii');
    for (let i = 0; i < data.length; i += 4) data[i] |= 128;
    return data;
  }
  return marked(expected).includes(marked(observed));
}

// Native events are ordered as samples, audio.done, transcript, transcript.done.
// A saved cursor can start partway through any of these groups.
class Speech {
  constructor(suffix = false, requested = true, streaming = false) {
    this.suffix = suffix;
    this.requested = requested;
    this.phase = 0;
    this.data = [];
    this.transcript = null;
    this.pcmBytes = 0;
    this.streaming = streaming;
    this.outsideText = streaming && !suffix;
    this.answerStart = false;
    this.answerHash = null;
    this.answerSize = 0;
    this.size = 0;
  }
  checkAnswer(text, id) {
    // A GET after the first audio chunk cannot extend the parent answer.
    if (!this.answerHash) return;
    if (this.answerSize && shortText(text, audioLimit)) {
      const raw = Buffer.from(text);
      if (this.answerSize <= raw.length && (!this.answerStart || this.answerSize === raw.length) &&
          createHash('sha256').update(raw.subarray(-this.answerSize)).digest('hex') ===
            this.answerHash.copy().digest('hex')) return;
    }
    throw new ResponseStreamProtocolError('Speech started before the answer was complete', id);
  }
  accept(kind, event, id) {
    if (!kind.startsWith('response.audio.')) {
      // Check visible parent boundaries without assuming a complete prefix.
      if (this.streaming && ['response.created', 'response.queued', 'response.in_progress'].includes(kind))
        this.outsideText = true;
      if (event.agent == null) {
        const delta = kind === 'response.output_text.delta' || kind === 'response.refusal.delta';
        const parent = event.item?.type === 'message' && event.item.agent == null;
        const part = ['output_text', 'refusal'].includes(event.part?.type);
        const start = (kind === 'response.content_part.added' && part) ||
          (kind === 'response.output_item.added' && parent);
        const end = kind === 'response.output_text.done' || kind === 'response.refusal.done' ||
          (kind === 'response.content_part.done' && part) || (kind === 'response.output_item.done' && parent);
        if (this.phase && (start || delta))
          throw new ResponseStreamProtocolError('Answer changed after speech began', id);
        if (delta) {
          this.outsideText = false;
          if (this.requested !== false) {
            this.answerHash ??= createHash('sha256');
            if (!shortText(event.delta, audioLimit)) this.answerSize = audioLimit + 1;
            else {
              this.answerHash.update(event.delta);
              this.answerSize += Buffer.byteLength(event.delta);
            }
          }
        } else if (start || end) {
          this.outsideText = true;
          if (!this.phase) {
            this.answerStart = start;
            this.answerHash = null;
            this.answerSize = 0;
          }
        }
      }
      if (!this.phase && ['response.created', 'response.in_progress',
        'response.output_text.delta', 'response.refusal.delta'].includes(kind)) this.suffix = false;
      return;
    }
    if (this.outsideText)
      throw new ResponseStreamProtocolError('Speech outside the open answer', id);
    const field = kind.slice('response.audio.'.length);
    // AudioProgress binds speech to the final answer, never an item.
    if (this.requested === false ||
        ['response','item','agent','output_index','item_id','content_index'].some(k => Object.hasOwn(event,k)))
      throw new ResponseStreamProtocolError('Unexpected speech event or owner', id);
    if (field.endsWith('done') && Object.hasOwn(event,'delta'))
      throw new ResponseStreamProtocolError('Unexpected speech payload on done', id);
    if (this.suffix && !this.phase) {
      if (field === 'done') this.phase = 1;
      if (field === 'transcript.delta') this.phase = 2;
      if (field === 'transcript.done') this.phase = 3;
    }
    if (field === 'delta' && this.phase <= 1) {
      if (this.data.at(-1)?.endsWith('='))
        throw new ResponseStreamProtocolError('Speech data after padding', id);
      this.pcmBytes += canonicalBytes(event.delta, 64 * 1024, id).length;
      this.data.push(event.delta);
      this.phase = 1;
    } else if (field === 'done' && this.phase === 1) {
      if (!this.suffix && this.pcmBytes % 2)
        throw new ResponseStreamProtocolError('Incomplete speech sample', id);
      this.phase = 2;
      return;
    } else if (field === 'transcript.delta' && this.phase === 2) {
      if (!shortText(event.delta, audioLimit)) throw new ResponseStreamProtocolError('Invalid speech transcript', id);
      this.transcript = event.delta;
      this.phase = 3;
    } else if (field === 'transcript.done' && this.phase === 3) {
      this.phase = 4;
      return;
    } else {
      throw new ResponseStreamProtocolError('Unexpected audio event order', id);
    }
    this.size += Buffer.byteLength(event.delta);
    if (this.size > audioLimit || this.data.length + Number(this.transcript !== null) > audioLimit / 256) {
      throw new ResponseStreamProtocolError('Audio event capacity exceeded', id);
    }
  }
  matches(audio, stored) {
    if (!this.phase) return stored || this.suffix;
    if (!stored && this.phase !== 4) return false;
    // A native transcript delta contains the whole utterance.
    if (this.transcript !== null && this.transcript !== audio.transcript) return false;
    const observed = this.data.join('');
    if (this.suffix && this.phase === 1) return pcmWindow(observed, audio.data);
    return matchesSegment(observed, audio.data, !this.suffix, this.phase >= 2);
  }
}

function verifyAudio(resource, id, speech, stored) {
  const audio = resource.q4t_audio;
  if (audio == null && Object.hasOwn(resource, 'q4t_audio'))
    throw new ResponseStreamProtocolError('Null speech receipt', id);
  if (!speech?.requested && !speech?.phase) speech = null;
  if (!speech && audio == null) return resource;
  const completed = resource.status === 'completed';
  // CompleteAudio publishes its closing events together. A fallback
  // read can follow a transport cut anywhere in a cancelled/failed stream.
  if (!completed && speech?.phase) {
    const prefix = speech.phase === 1 && !speech.data.at(-1).endsWith('=');
    if (!prefix && (resource.status === 'incomplete' || (!stored && speech.phase !== 4)))
      throw new ResponseStreamProtocolError('Invalid interrupted speech ending', id);
    const answer = speech.answerHash || speech.transcript ? speechText(resource, id) : '';
    speech.checkAnswer(answer, id);
    if (speech.transcript !== null && speech.transcript !== answer)
      throw new ResponseStreamProtocolError('Interrupted speech transcript differs from answer', id);
  }
  const text = completed ? speechText(resource, id) : '';
  if (completed && speech?.phase) speech.checkAnswer(text, id);
  if (!text) {
    if (audio != null || (completed && speech?.phase)) {
      throw new ResponseStreamProtocolError('Unexpected speech without an answer', id);
    }
    return resource; // Cancellation or budget exhaustion can retain partial events.
  }
  if (!keys(audio, ['format', 'sample_rate_hz', 'channels', 'data', 'sha256', 'transcript']) ||
      audio.format !== 'pcm16' || audio.sample_rate_hz !== 24000 || audio.channels !== 1 ||
      audio.transcript !== text || !shortText(text, audioLimit)) {
    throw new ResponseStreamProtocolError('Missing or inconsistent speech receipt', id);
  }
  const data = canonicalBytes(audio.data, audioLimit, id);
  if (data.length % 2 || audio.sha256 !== createHash('sha256').update(data).digest('hex')) {
    throw new ResponseStreamProtocolError('Invalid speech samples or digest', id);
  }
  if (speech && !speech.matches(audio, stored)) {
    throw new ResponseStreamProtocolError('Stream differs from speech receipt', id);
  }
  return resource;
}

const textEvents = new Map([
  ['output_text', 'output_text'], ['refusal', 'refusal'],
  ['reasoning_text', 'reasoning_text'], ['reasoning_summary_text', 'summary_text'],
].flatMap(([tag, family]) =>
  ['delta', 'done'].map(action => ['response.' + tag + '.' + action, [action, family]])));

// Full content carries token bytes. Delta and done events carry only the
// ordered scores, including each sampled token's alternatives.
function scoreSelectors(options, id) {
  if (options == null) return [];
  if (!Array.isArray(options) || Array.from(options).some(k => typeof k !== 'string')) {
    throw new ResponseStreamProtocolError('Invalid include selectors', id);
  }
  return [...new Set(options)].sort();
}

function scoreOptions(request, id, defaults = {}) {
  // PromptRegistry replaces the whole field, including an explicit null.
  const { top_logprobs: top = defaults.top_logprobs, include = defaults.include } = request;
  if (top != null && (!Number.isInteger(top) || top < 0 || top > 20)) {
    throw new ResponseStreamProtocolError('Invalid top_logprobs', id);
  }
  return [top ?? 0, scoreSelectors(include, id)];
}

function promptScores(request, source, id) {
  // Score settings must come from an independently retained registry version.
  if (source == null) return null;
  const selected = promptSignature(request.prompt, id, false);
  const { definition, version } = source;
  if (!selected || !object(source) || source.object !== 'prompt.version' ||
      source.id !== request.prompt.id || typeof version !== 'string' || !/^[1-9][0-9]{0,8}$/.test(version) ||
      (selected.version != null && selected.version !== version) || !object(definition) ||
      (definition.api !== undefined && definition.api !== 'responses') || !object(definition.request)) {
    throw new ResponseStreamProtocolError('Invalid registered prompt version', id);
  }
  const [top, selectors] = scoreOptions(request, id, definition.request);
  if (selectors.some(k => !retrievalFields.has(k))) {
    throw new ResponseStreamProtocolError('Invalid registered prompt selectors', id);
  }
  return [version, top, selectors];
}

function checkPromptTop(resource, profile, id) {
  if (profile && (Object.hasOwn(resource, 'created_at') || Object.hasOwn(resource, 'top_logprobs')) &&
      resource.top_logprobs !== profile[1]) {
    throw new ResponseStreamProtocolError('Response top_logprobs differs from prompt', id);
  }
}

class Probabilities {
  static forRequest(request, retrievalInclude, id, profile) {
    if (request == null && retrievalInclude != null) {
      throw new ResponseStreamProtocolError('GET projection requires the original request', id);
    }
    return request == null ? null : new Probabilities(request, retrievalInclude, id, profile);
  }

  constructor(request, retrievalInclude, id, profile) {
    const [top, include] = profile ? profile.slice(1) : scoreOptions(request, id);
    this.include = include;
    const selected = include.includes('message.output_text.logprobs');
    this.top = top;
    const scored = selected || top > 0;
    // An initial background stream subscribes via GET after prompt expansion.
    if (retrievalInclude != null) this.visible =
      scoreSelectors(retrievalInclude, id).includes('message.output_text.logprobs') && scored;
    else if (request.background === true && request.stream === true) this.visible = selected;
    else this.visible = scored;
    this.rows = new Map();
    this.remaining = 32 * 1024 * 1024;
  }

  snapshot(source, id, full) {
    const values = source?.logprobs;
    if (values == null && !this.visible) return ['', []];
    if (!Array.isArray(values) || (values.length && !this.visible)) {
      throw new ResponseStreamProtocolError('Missing or unexpected logprobs', id);
    }
    const pieces = [], octets = [];
    const token = row => {
      const text = row?.token, score = row?.logprob, raw = row?.bytes;
      if (typeof text !== 'string' || text.length > this.remaining ||
          /[\uD800-\uDFFF]/u.test(text) || !Number.isFinite(score) || score > 0) {
        throw new ResponseStreamProtocolError('Invalid token or logprob', id);
      }
      if (full) {
        if (!Array.isArray(raw) || raw.length > this.remaining ||
            raw.some(v => !Number.isInteger(v) || v < 0 || v > 255)) {
          throw new ResponseStreamProtocolError('Invalid probability token bytes', id);
        }
        octets.push(Buffer.from(raw));
        this.remaining -= raw.length;
      } else if (raw != null) {
        throw new ResponseStreamProtocolError('Unexpected event token bytes', id);
      }
      return [text, score];
    };
    for (const row of values) {
      const top = row?.top_logprobs;
      if (!Array.isArray(top) || top.length > this.top) {
        throw new ResponseStreamProtocolError('Invalid top_logprobs candidates', id);
      }
      // Escaping token-internal newlines keeps segment boundaries unambiguous.
      const line = JSON.stringify([token(row), top.map(token)]) + '\n';
      this.remaining -= 64 + Buffer.byteLength(line);
      if (this.remaining < 0) throw new ResponseStreamProtocolError('Probability receipt capacity exceeded', id);
      pieces.push(line);
    }
    return [pieces.join(''), octets];
  }

  accept(index, [action, n, family], source, id) {
    if (action === 'open') return;
    if (action === 'close') {
      source.content.forEach((part, i) => this.accept(index, ['end', i, part.type], part, id));
      return;
    }
    if (family !== 'output_text') {
      if (source.logprobs != null && !isDeepStrictEqual(source.logprobs, [])) {
        throw new ResponseStreamProtocolError('Unexpected refusal logprobs', id);
      }
      return;
    }
    const key = index + ':' + n;
    if (!this.rows.has(key)) this.rows.set(key, {});
    const state = this.rows.get(key);
    const rows = this.snapshot(source, id, action === 'start' || action === 'end');
    if (action === 'delta') {
      (state.delta ??= []).push(rows[0]);
    } else if (action === 'start') {
      if (rows[0]) throw new ResponseStreamProtocolError('Nonempty initial logprobs', id);
      state.start = true;
    } else if (state[action] && !isDeepStrictEqual(state[action], rows)) {
      throw new ResponseStreamProtocolError('Conflicting probability snapshots', id);
    } else state[action] = rows;
  }

  checkTop(resource, id) {
    if ((resource.top_logprobs != null || this.top) && resource.top_logprobs !== this.top) {
      throw new ResponseStreamProtocolError('Response top_logprobs differs from request', id);
    }
  }

  verify(resource, id) {
    if (resource.status !== 'completed' && !this.rows.size) {
      // Diagnostic output may omit scores. Check any actual rows.
      for (const item of Array.isArray(resource.output) ? resource.output : []) {
        if (item?.type !== 'message' || !Array.isArray(item.content)) continue;
        for (const part of item.content) {
          if (part?.logprobs == null || (Array.isArray(part.logprobs) && !part.logprobs.length)) continue;
          if (part.type !== 'output_text') {
            throw new ResponseStreamProtocolError('Unexpected non-text logprobs', id);
          }
          this.checkTop(resource, id);
          this.snapshot(part, id, true);
        }
      }
      return;
    }
    this.checkTop(resource, id);
    if (!Array.isArray(resource.output)) {
      if (this.visible) throw new ResponseStreamProtocolError('Missing probability output', id);
      return;
    }
    for (const [index, item] of resource.output.entries()) {
      if (item?.type !== 'message') continue;
      if (!Array.isArray(item.content)) {
        if (this.visible) throw new ResponseStreamProtocolError('Invalid probability message', id);
        continue;
      }
      for (const [n, part] of item.content.entries()) {
        if (part?.type !== 'output_text') {
          if (part?.logprobs != null && !isDeepStrictEqual(part.logprobs, [])) {
            throw new ResponseStreamProtocolError('Unexpected non-text logprobs', id);
          }
          continue;
        }
        const rows = this.snapshot(part, id, true);
        if (this.visible && (typeof part.text !== 'string' || Boolean(part.text) !== Boolean(rows[0]))) {
          throw new ResponseStreamProtocolError('Logprobs do not match visible content', id);
        }
        const state = this.rows.get(index + ':' + n);
        if ((state?.end && !isDeepStrictEqual(state.end, rows)) ||
            (state?.done && state.done[0] !== rows[0]) ||
            (state?.delta && !matchesSegment('\n' + state.delta.join(''), '\n' + rows[0],
                                             Boolean(state.start), Boolean(state.done)))) {
          throw new ResponseStreamProtocolError('Stream differs from terminal logprobs', id);
        }
      }
    }
  }
}

function codePoints(text) {
  let count = 0;
  for (const _ of text) count++;
  return count;
}

// One contiguous interval of deltas and citations in an output_text part.
class OutputText {
  fragments = [];
  characters = 0;
  references = [];

  append(key, value) {
    if (key[0] === 'delta') {
      this.fragments.push(value);
      this.characters += codePoints(value);
    } else {
      this.references.push([key[3], value, this.characters]);
    }
  }

  matches([text, annotations], begins, ends) {
    const seen = this.fragments.join('');
    if (!matchesSegment(seen, text, begins, ends)) return false;
    if (!annotations.length) return !this.references.length;
    // A cursor can omit earlier references. Recovery can omit later ones.
    const first = this.references[0]?.[0] ?? (ends ? annotations.length : 0);
    const stop = first + this.references.length;
    if ((begins && first) || stop > annotations.length || (ends && stop !== annotations.length)) return false;
    // The latest possible match bounds the prefix when both ends are missing.
    const prefix = begins ? 0 : codePoints(text.slice(0, text.lastIndexOf(seen)));
    for (let i = 0; i < first; i++) {
      if (annotations[i][3] > prefix) return false;
    }
    return this.references.every(([number, ref, length], i) =>
      number === first + i && isDeepStrictEqual(ref, annotations[number]) && ref[3] <= prefix + length);
  }
}

// Compare each visible message's received interval with its terminal parts.
const sandboxRoot = 'sandbox:/mnt/data/';
const sandboxDelimiter = /[)>\x60"' \t\r\n]/;

function checkSandboxLinks(text, annotations, id) {
  const paths = new Map(), files = new Map();
  // Move through UTF-16 once. Native offsets count Unicode code points.
  let point = 0, offset = 0;
  function advance(end) {
    while (point < end) {
      offset += text.codePointAt(offset) > 0xffff ? 2 : 1;
      point++;
    }
    return offset;
  }
  for (const [kind, [container, file, filename], start, end] of annotations) {
    if (kind !== 'container_file_citation') continue;
    if (start < point || end - start > sandboxRoot.length + 3 * 1024) {
      throw new ResponseStreamProtocolError('Invalid sandbox citation span', id);
    }
    const url = text.slice(advance(start), advance(end));
    if (!url.startsWith(sandboxRoot) || sandboxDelimiter.test(url) ||
        (offset < text.length && !sandboxDelimiter.test(text[offset]))) {
      throw new ResponseStreamProtocolError('Invalid sandbox citation URL', id);
    }
    let path;
    try {
      path = decodeURIComponent(url.slice(sandboxRoot.length));
    } catch {
      throw new ResponseStreamProtocolError('Invalid sandbox citation encoding', id);
    }
    const parts = path.split('/');
    const identity = container + '/' + file;
    if (Buffer.byteLength(path) > 1024 || /[\\:\x00-\x1f\x7f]/.test(path) ||
        parts.some(p => !p || p === '.' || p === '..') || parts.at(-1) !== filename ||
        (paths.has(path) && paths.get(path) !== identity) ||
        (files.has(identity) && files.get(identity) !== path)) {
      throw new ResponseStreamProtocolError('Container file differs from sandbox URL', id);
    }
    paths.set(path, identity);
    files.set(identity, path);
  }
}

function shellSource(item) {
  const parent = item.caller?.type === 'program' ? item.caller.caller_id : null;
  const owner = item.environment?.type === 'container_reference' ? item.environment.container_id : null;
  return { parent, owner };
}

function shellContract(item) {
  // Freeze the constraints, not the commands or their results.
  const { parent, owner } = shellSource(item);
  const { commands, max_output_length: limit, timeout_ms: timeout } = item.action ?? {};
  if (!shortText(owner, 1024) || !Array.isArray(commands) || !commands.length || commands.length > 64 ||
      (item.status != null && item.status !== 'completed') ||
      !commands.every(c => c === '' || shortText(c, 65536)) ||
      [limit, timeout].some(n => n != null && (!Number.isInteger(n) || n < 0 || n > 2147483647))) return null;
  return { parent, owner, count: commands.length, limit: limit ?? null, timed: timeout != null };
}

function shellWorkspace(workspaces, parent, owner, id) {
  if (parent == null) return;
  if (!shortText(parent, 256) || (workspaces.has(parent) && workspaces.get(parent) !== owner)) {
    throw new ResponseStreamProtocolError('Program shell workspace changed', id);
  }
  workspaces.set(parent, owner);
}

function shellEnvironment(catalog, parent, owner, id) {
  if (!catalog.shellEnv) return;
  let { local, container } = catalog.shellEnv;
  if (catalog.registeredContext && !local) {
    if (!applicationId(owner) || !owner.startsWith('cntr_'))
      throw new ResponseStreamProtocolError('Invalid shell container',id);
    // Program workspaces have a lifetime separate from this turn's direct calls.
    if (parent == null && container == null) {
      catalog.shellContainer ??= owner;
      container = catalog.shellContainer;
    }
  }
  if (local !== (owner == null) || (container != null && container !== owner) ||
      (parent != null && !catalog.actions.get('shell').includes('programmatic'))) {
    throw new ResponseStreamProtocolError('Shell environment differs from request', id);
  }
}

function shellResult(item, source, id, { historical = false, partial = false } = {}) {
  if (!source || source.parent !== shellSource(item).parent) {
    throw new ResponseStreamProtocolError('Invalid hosted shell pairing', id);
  }
  if (historical) {
    // An input result may omit its status or nullable budget.
    if (item.status != null && item.status !== 'completed') {
      throw new ResponseStreamProtocolError('Uncommitted program shell result', id);
    }
    shellOutput(Object.hasOwn(item, 'max_output_length') ? item : {
      output: item.output, status: 'completed', max_output_length: source.limit,
    }, id);
  }
  if (item.output.length > source.count || (!partial && source.count !== item.output.length) ||
      ((!historical || Object.hasOwn(item, 'max_output_length')) && source.limit !== (item.max_output_length ?? null)) ||
      (!source.timed && item.output.some(r => r.outcome.type === 'timeout'))) {
    throw new ResponseStreamProtocolError('Shell output conflicts with command', id);
  }
}

function shellHistory(input, opaquePrefix, id) {
  const workspaces = new Map();
  const calls = new Map(), pending = new Map(), other = new Set(), visible = new Set();
  const items = Array.isArray(input) ? input : [];
  const declared = new Set(items.filter(t => t?.type === 'program').map(t => t.call_id));
  const opened = new Set(), ended = new Set(), parents = new Map();
  for (const [index, row] of items.entries()) {
    if (opaqueTools(row, index)) {
      // A gap can hide activity for earlier programs, never a later one's child.
      opaquePrefix = true;
      visible.clear();
      pending.clear();
      continue;
    }
    const call = row?.call_id;
    if (typeof call !== 'string') {
      if (row?.type === 'shell_call' || row?.type === 'shell_call_output') {
        throw new ResponseStreamProtocolError('Missing historical shell identity', id);
      }
      continue;
    }
    if (row.type === 'program') {
      visible.add(call);
      opened.add(call);
    } else if (row.type === 'program_output') {
      ended.add(call);
    } else if (row.type === 'shell_call' || row.type === 'shell_call_output') {
      const { parent, owner } = shellSource(row);
      if (!shortText(call, 256) || (row.caller?.type === 'program' &&
          (!shortText(parent, 256) || ended.has(parent) ||
           (!opened.has(parent) && (declared.has(parent) || !opaquePrefix))))) {
        throw new ResponseStreamProtocolError('Invalid historical shell identity', id);
      }
      if (row.type === 'shell_call') {
        if (calls.has(call)) throw new ResponseStreamProtocolError('Repeated historical shell call', id);
        // ProgramShellEnvironment resolves even an automatic declaration.
        // Only a direct archive can omit the field.
        if (parent != null && !isDeepStrictEqual(row.environment, { type: 'local' }) &&
            (!shortText(owner, 1024) || !isDeepStrictEqual(row.environment,
              { type: 'container_reference', container_id: owner }))) {
          throw new ResponseStreamProtocolError('Invalid program shell environment', id);
        }
        shellWorkspace(workspaces, parent, owner, id);
        const source = shellContract(row);
        if (row.environment?.type === 'container_reference' && !source) {
          throw new ResponseStreamProtocolError('Invalid historical shell contract', id);
        }
        parents.set(call, parent); // Visible local calls have no hosted budget.
        calls.set(call, source);
        if (source && parent) pending.set(call, parent);
        continue;
      }
      if (calls.has(call)) {
        if (!parents.has(call) || parents.get(call) !== parent) {
          throw new ResponseStreamProtocolError('Invalid historical shell result', id);
        }
        parents.delete(call);
        if (calls.get(call)) shellResult(row, calls.get(call), id, { historical: true });
      } else if (!opaquePrefix || visible.has(parent)) {
        throw new ResponseStreamProtocolError('Missing historical shell call', id);
      }
      calls.set(call, null);
      pending.delete(call);
    } else other.add(call);
  }
  return { calls, pending, other, visible, workspaces };
}

function checkShellPairs(output, catalog, declared, id, interrupted, events) {
  const history = catalog.shells;
  if (!history.pending.size && !output.some(t => ['shell_call', 'shell_call_output'].includes(t?.type))) return;
  const workspaces = new Map(history.workspaces);
  const current = new Map(), consumed = new Set(), ended = new Set(catalog.endedPrograms);
  const pending = new Map();
  function register(call, parent) {
    if (!pending.has(parent)) pending.set(parent, new Set());
    pending.get(parent).add(call);
  }
  for (const [call, parent] of history.pending) register(call, parent);
  const reserved = new Set([...history.other, ...catalog.priorPrograms, ...ended, ...declared]);
  // Only newly declared programs use this turn's automatic declaration.
  const automatic = catalog.registeredContext && catalog.shellEnv && !catalog.shellEnv.local &&
    catalog.shellEnv.container == null;
  const assigned = new Set();
  for (const item of output) {
    if (automatic && item?.type === 'program' && typeof item.call_id === 'string') {
      if (!applicationId(item.id)) throw new ResponseStreamProtocolError('Invalid shell program ID',id);
      // ProgramShellEnvironment binds the workspace to the item ID.
      const workspace = 'cntr_' + createHash('sha256').update(item.id + '/shell').digest('hex').slice(0,32);
      shellWorkspace(workspaces,item.call_id,workspace,id);
      assigned.add(workspace);
    }
    if (item?.type !== 'shell_call' && item?.type !== 'shell_call_output' && typeof item?.call_id === 'string') {
      reserved.add(item.call_id);
    }
    if (item?.caller?.type === 'program') reserved.add(item.caller.caller_id);
  }
  for (const [index, item] of output.entries()) {
    const { type, call_id: call } = item ?? {};
    if (type === 'program_output' && typeof call === 'string') {
      if (item.status === 'completed' && pending.get(call)?.size) {
        throw new ResponseStreamProtocolError('Program completed before shell result', id);
      }
      ended.add(call);
    }
    if (type !== 'shell_call' && type !== 'shell_call_output') continue;
    const partial = interrupted && item.status === 'incomplete';
    if (!partial && item.status !== 'completed') {
      throw new ResponseStreamProtocolError('Invalid hosted shell pairing', id);
    }
    if (!shortText(call, 256) || consumed.has(call) || reserved.has(call)) {
      throw new ResponseStreamProtocolError('Invalid hosted shell pairing', id);
    }
    if (type === 'shell_call') {
      if (current.has(call) || history.calls.has(call)) {
        throw new ResponseStreamProtocolError('Duplicate hosted shell call', id);
      }
      if (partial) {
        current.set(call, null); // A proposal cannot authorize a result.
        continue;
      }
      const { parent, owner } = shellSource(item);
      if (parent == null && assigned.has(owner))
        throw new ResponseStreamProtocolError('Direct call used a program workspace',id);
      shellWorkspace(workspaces, parent, owner, id);
      shellEnvironment(catalog, parent, owner, id);
      current.set(call, shellContract(item));
      if (parent && owner) register(call, parent);
      continue;
    }
    consumed.add(call);
    const { parent } = shellSource(item);
    if (ended.has(parent)) throw new ResponseStreamProtocolError('Shell result after program end', id);
    if (history.other.has(parent) || history.calls.has(parent)) {
      throw new ResponseStreamProtocolError('Invalid hosted shell parent', id);
    }
    let source;
    if (current.has(call)) {
      source = current.get(call);
      current.delete(call);
    } else {
      // Only a previously dispatched program child may omit the call.
      if (!parent || declared.has(parent)) {
        throw new ResponseStreamProtocolError('Missing hosted shell call', id);
      }
      if (!history.calls.has(call) && !catalog.closed && !history.visible.has(parent)) {
        // A hidden dispatch must still be possible in the known workspace.
        if (workspaces.has(parent)) {
          const owner = workspaces.get(parent);
          if (owner == null) throw new ResponseStreamProtocolError('Unexpected hosted shell result', id);
          shellEnvironment(catalog, parent, owner, id);
        } else if (catalog.shellEnv && (catalog.shellEnv.local || !catalog.actions.get('shell').includes('programmatic'))) {
          throw new ResponseStreamProtocolError('Unexpected hosted shell result', id);
        }
        continue;
      }
      source = history.calls.get(call);
      if (source) shellEnvironment(catalog, parent, source.owner, id);
    }
    shellResult(item, source, id, { partial });
    if (partial) {
      const last = events.get(index)?.phases?.at(-1);
      if (last && last.index >= source.count) {
        throw new ResponseStreamProtocolError('Unexpected unfinished shell command', id);
      }
      continue; // An interrupted result cannot settle its parent.
    }
    pending.get(parent)?.delete(call);
  }
  if (!interrupted && [...current.values()].some(Boolean)) {
    throw new ResponseStreamProtocolError('Missing hosted result', id);
  }
}

function checkContainerOwners(resource, id, history) {
  if (!['completed', 'incomplete'].includes(resource.status) || !Array.isArray(resource.output)) return;
  const shells = new Map(history), owners = new Set();
  const programs = new Set(), projected = new Map(), unknown = new Set();
  let slots = 0;
  for (const item of resource.output) {
    const call = item?.call_id;
    if (item?.type === 'program' && typeof call === 'string') {
      programs.add(call);
    } else if (item?.type === 'shell_call' && typeof call === 'string') {
      shells.set(call, shellSource(item));
    } else if (item?.type === 'shell_call_output' && typeof call === 'string' && item.status === 'completed') {
      const parent = item.caller?.type === 'program' ? item.caller.caller_id : null;
      const source = shells.get(call);
      if (typeof source?.owner === 'string' && source.parent === parent) owners.add(source.owner);
      else if (!source && shortText(parent, 256) && !programs.has(parent)) {
        if (!projected.has(parent)) projected.set(parent, new Set());
        projected.get(parent).add(call);
      }
    } else if (item?.type === 'program_output' && typeof call === 'string' && item.status === 'completed') {
      // A recovered shell result without its input can explain at most one owner.
      slots += projected.get(call)?.size ?? 0;
      projected.delete(call);
    } else if (item?.type === 'code_interpreter_call' && ['completed', 'failed'].includes(item.status)) {
      if (typeof item.container_id === 'string') owners.add(item.container_id);
    } else if (item?.type === 'message' && Array.isArray(item.content)) {
      for (const part of item.content) {
        for (const ref of Array.isArray(part?.annotations) ? part.annotations : []) {
          if (ref?.type === 'container_file_citation' && !owners.has(ref.container_id)) {
            unknown.add(ref.container_id);
            if (unknown.size > slots) throw new ResponseStreamProtocolError('Unmatched container citation owner', id);
          }
        }
      }
    }
  }
}

class Messages {
  constructor(suffix, probabilities, include, retrievalInclude) {
    this.probabilities = probabilities;
    this.suffix = suffix;
    const selector = 'reasoning.encrypted_content';
    this.sealed = (include ?? []).includes(selector) && (retrievalInclude == null || retrievalInclude.includes(selector));
    this.rows = new Map();
    this.phases = new Map();
    this.other = new Map();
    this.size = 0;
  }

  rememberOutput(index, item, id, event, projection) {
    const running = event.type === 'response.compaction.compacting';
    if (!running && !otherOutput(item, id)) return this.rememberPhase(index, item, id, event);
    const done = event.type === 'response.output_item.done';
    const type = running ? 'compaction' : item.type;
    const identifier = running ? event.item_id : item.id;
    const prior = this.other.get(index);
    if (!validSequence(index) || index >= 512 || !shortText(identifier, 1024) ||
        (prior && (prior.done || prior.id !== identifier || prior.type !== type ||
          (!running && !done) || (running && prior.running)))) {
      throw new ResponseStreamProtocolError('Invalid supplemental output event', id);
    }
    // Only compaction is progressive here. Results and approvals are
    // published whole, including the action they settle, even on added.
    // A finished result must carry its payload. Leave unfinished notices
    // eligible for recovery, but reject visible conflicts before EOF.
    if (['function_call_output','custom_tool_call_output','computer_call_output'].includes(type)) {
      const present = Object.hasOwn(item, 'output');
      if (!present && (done || item.status === 'completed'))
        throw new ResponseStreamProtocolError('Missing tool result output', id);
      if (present && type === 'computer_call_output')
        checkReturnedScreenshot(item.output, projection, id);
      else if (present)
        checkResultContent(item.output, type, id, {strict:true});
    }
    const compact = type === 'compaction';
    if (compact) {
      let valid;
      if (running) valid = prior || this.suffix;
      else if (done) {
        valid = prior ? prior.running : this.suffix || this instanceof ProjectedAnnotations;
        valid &&= nonempty(item.encrypted_content) && !Object.hasOwn(item, 'status');
      } else {
        valid = keys(item, ['type','id','encrypted_content']) && item.encrypted_content === '';
      }
      if (!valid) throw new ResponseStreamProtocolError('Invalid compaction event', id);
    }
    const digest = compact && !done ? null : toolDigest(item, id);
    if (prior?.digest && prior.digest !== digest) {
      throw new ResponseStreamProtocolError('Supplemental output changed in stream', id);
    }
    this.other.set(index, {type, id:identifier, digest, done, running});
    return true;
  }

  rememberPhase(index, item, id, event) {
    if (item?.type !== 'message') return false;
    const phase = messagePhase(item, id);
    const outer = this.speaker(event, id), nested = this.speaker(item, id);
    if (outer && nested && outer !== nested) {
      throw new ResponseStreamProtocolError('Message agent differs from event', id);
    }
    const speaker = nested ?? outer;
    if (phase == null && !speaker) return false;
    if (!validSequence(index) || index >= 512 || !shortText(item.id, 1024)) {
      throw new ResponseStreamProtocolError('Invalid phased message identity', id);
    }
    const previous = this.phases.get(index);
    if (previous && (previous.identifier !== item.id || previous.speaker !== speaker ||
        (previous.phase && phase && previous.phase !== phase))) {
      throw new ResponseStreamProtocolError('Message phase or owner changed in stream', id);
    }
    this.phases.set(index, { identifier: item.id, speaker, phase: phase ?? previous?.phase });
    return true;
  }

  verifyPhases(output, id, complete) {
    if (complete && !this.suffix && !(this instanceof ProjectedAnnotations) &&
        Array.isArray(output) && output.some((item,i) => item?.type === 'compaction' && !this.other.has(i))) {
      throw new ResponseStreamProtocolError('Missing compaction event', id);
    }
    for (const [index, seen] of this.other) {
      const item = Array.isArray(output) ? output[index] : null;
      if (item?.type !== seen.type || item.id !== seen.id || (complete && !seen.done) ||
          (seen.digest && toolDigest(item,id) !== seen.digest)) {
        throw new ResponseStreamProtocolError('Supplemental output changed at terminal', id);
      }
    }
    for (const [index, expected] of this.phases) {
      const item = Array.isArray(output) ? output[index] : null;
      if (item?.type !== 'message' || item.id !== expected.identifier ||
          this.speaker(item, id) !== expected.speaker || (expected.phase && item.phase !== expected.phase)) {
        throw new ResponseStreamProtocolError('Message phase or owner changed at terminal', id);
      }
    }
  }

  value(value, id) {
    if (typeof value !== 'string' || /[\uD800-\uDFFF]/u.test(value)) {
      throw new ResponseStreamProtocolError('Invalid message text', id);
    }
    this.size += 64 + Buffer.byteLength(value);
    if (this.size > 32 * 1024 * 1024) {
      throw new ResponseStreamProtocolError('Message stream capacity exceeded', id);
    }
    return value;
  }

  speaker(value, id) {
    const name = agentOwner(value, id);
    return name == null ? null : this.value(name, id);
  }

  annotation(ref, id, limit = Infinity) {
    const kind = ref?.type;
    let fields;
    if (kind === 'url_citation') fields = ['url', 'title'];
    else if (kind === 'container_file_citation') fields = ['container_id', 'file_id', 'filename'];
    else if (kind === 'file_citation') fields = ['file_id', 'filename'];
    else if (kind === 'file_path') fields = ['file_id'];
    else throw new ResponseStreamProtocolError('Invalid text annotation type', id);
    const names = fields.map(k => this.value(ref[k], id));
    if (names.some((s, i) => !s && fields[i] !== 'title')) {
      throw new ResponseStreamProtocolError('Missing annotation identity', id);
    }
    if (kind === 'container_file_citation') {
      if (names.slice(0, 2).some(s => s.length > 128 || /[^A-Za-z0-9_-]/.test(s)) ||
          ['.', '..'].includes(names[2]) || Buffer.byteLength(names[2]) > 1024 || /[\\:/\x00-\x1f\x7f]/.test(names[2])) {
        throw new ResponseStreamProtocolError('Invalid container file identity', id);
      }
    }
    if (kind === 'url_citation') {
      const [url] = names;
      if (Buffer.byteLength(url) > 8192 || !/^[A-Za-z][A-Za-z0-9+.-]*:/.test(url) || /[\x00-\x20\x7f]/.test(url)) {
        throw new ResponseStreamProtocolError('Invalid citation URI', id);
      }
    }
    const single = kind === 'file_citation' || kind === 'file_path';
    const start = single ? null : ref.start_index, end = single ? ref.index : ref.end_index;
    if (!validSequence(end) || (!single && (!validSequence(start) || start >= end)) || end > limit) {
      throw new ResponseStreamProtocolError('Invalid annotation range', id);
    }
    return [kind, names, start, end];
  }

  annotations(part, text, id) {
    const refs = part.annotations ?? [];
    if (!Array.isArray(refs) || (refs.length && part.type !== 'output_text')) {
      throw new ResponseStreamProtocolError('Invalid text annotations', id);
    }
    if (!refs.length) return [];
    // q4t uses Unicode code points. JS string.length counts UTF-16 units.
    const length = codePoints(text);
    const annotations = refs.map(ref => this.annotation(ref, id, length));
    checkSandboxLinks(text, annotations, id);
    return annotations;
  }

  content(item, id) {
    if (item.role !== 'assistant' || !Array.isArray(item.content)) {
      throw new ResponseStreamProtocolError('Invalid message snapshot', id);
    }
    return item.content.map(part => {
      if (!['output_text', 'refusal'].includes(part?.type) ||
          (part.type === 'output_text' && refusalMarker(part))) {
        throw new ResponseStreamProtocolError('Unexpected message part', id);
      }
      const text = this.value(part.type === 'output_text' ? part.text : part.refusal, id);
      return [part.type, text, this.annotations(part, text, id)];
    });
  }

  snapshot(item, id) {
    if (item.type === 'message') return ['message', item.status ?? null, null, this.content(item, id)];
    // A summary-only item may omit content entirely.
    const opaque = item.encrypted_content ?? null;
    if (opaque !== null && !this.value(opaque, id)) {
      throw new ResponseStreamProtocolError('Empty encrypted reasoning', id);
    }
    const values = [];
    for (const [parts, family] of [[item.content ?? [], 'reasoning_text'], [item.summary, 'summary_text']]) {
      if (!Array.isArray(parts)) throw new ResponseStreamProtocolError('Invalid reasoning snapshot', id);
      for (const part of parts) {
        if (part?.type !== family) throw new ResponseStreamProtocolError('Invalid reasoning part', id);
        values.push([family, this.value(part.text, id), []]);
      }
    }
    return ['reasoning', item.status, opaque, values];
  }

  accept(kind, event, id) {
    const { item, part, output_index: index } = event;
    let identifier, key, value, source, itemType;
    if (kind === 'response.output_item.added' || kind === 'response.output_item.done') {
      itemType = item?.type;
      if (!['message', 'reasoning'].includes(itemType)) return false;
      identifier = item.id;
      key = [kind.endsWith('.added') ? 'open' : 'close'];
      source = item;
      value = this.snapshot(item, id);
    } else if (kind === 'response.output_text.annotation.added') {
      const { content_index: position, annotation_index: number } = event;
      if (!validSequence(position) || !validSequence(number)) {
        throw new ResponseStreamProtocolError('Invalid annotation position', id);
      }
      itemType = 'message';
      identifier = event.item_id;
      key = ['annotation', position, 'output_text', number];
      value = this.annotation(event.annotation, id);
    } else {
      let action, family;
      if (['response.content_part.added', 'response.content_part.done'].includes(kind) &&
          refusalMarker(part) && part.type !== 'refusal') {
        throw new ResponseStreamProtocolError('Invalid refusal part type', id);
      }
      if (textEvents.has(kind)) {
        [action, family] = textEvents.get(kind);
        source = event;
      } else if (['response.content_part.added', 'response.content_part.done'].includes(kind) &&
                 ['output_text', 'refusal', 'reasoning_text'].includes(part?.type)) {
        action = kind.endsWith('.added') ? 'start' : 'end';
        family = part.type;
        source = part;
      } else if (['response.reasoning_summary_part.added', 'response.reasoning_summary_part.done'].includes(kind)) {
        if (part?.type !== 'summary_text') throw new ResponseStreamProtocolError('Invalid reasoning summary part', id);
        action = kind.endsWith('.added') ? 'start' : 'end';
        family = 'summary_text';
        source = part;
      } else return false;
      itemType = ['output_text', 'refusal'].includes(family) ? 'message' : 'reasoning';
      identifier = event.item_id;
      const position = family === 'summary_text' ? event.summary_index : event.content_index;
      if (!validSequence(position)) throw new ResponseStreamProtocolError('Invalid content position', id);
      key = [action, position, family];
      const field = action === 'delta' ? 'delta' : family === 'refusal' ? 'refusal' : 'text';
      value = this.value(source[field], id);
      if (action === 'start' || action === 'end') value = [value, this.annotations(source, value, id)];
      if (action === 'end' && family === 'summary_text') value.push(event.status ?? null);
    }
    if (!validSequence(index) || index >= 512 || !shortText(identifier, 1024)) {
      throw new ResponseStreamProtocolError('Invalid message position or ID', id);
    }
    this.value(identifier, id); // Also bound snapshots with empty content.
    const speaker = this.speaker(event, id);
    if (['open', 'close'].includes(key[0]) && this.speaker(item, id) !== speaker) {
      throw new ResponseStreamProtocolError('Message agent differs from event', id);
    }
    if (!this.rows.has(index)) this.rows.set(index, { identifier, speaker, events: [] });
    const row = this.rows.get(index);
    if (row.identifier !== identifier || row.speaker !== speaker) {
      throw new ResponseStreamProtocolError('Message ID or agent changed in stream', id);
    }
    if (itemType === 'message' && key[0] !== 'annotation') this.probabilities?.accept(index, key, source, id);
    if (['delta', 'annotation'].includes(key[0]) && key[2] === 'output_text') {
      const group = ['body', key[1], 'output_text'];
      if (!row.events.length || !sameFields(row.events.at(-1)[0], group)) row.events.push([group, new OutputText()]);
      row.events.at(-1)[1].append(key, value);
    } else if (key[0] === 'delta') {
      if (!row.events.length || !sameFields(row.events.at(-1)[0], key)) row.events.push([key, []]);
      row.events.at(-1)[1].push(value);
    } else row.events.push([key, value]);
    return true;
  }

  verify(resource, id, stored) {
    // Fail() leaves open parts without done events. A cancelled lookup
    // can also stop mid-item. Both must preserve the observed interval.
    const interrupted = this.rows.size > 0 &&
      (resource.status === 'failed' || (stored && resource.status === 'cancelled'));
    const partial = interrupted || resource.status === 'incomplete';
    if (!partial && resource.status !== 'completed') return;
    // Older notifications can stop mid-part. Native budget exhaustion
    // closes every visible text item before publishing the terminal.
    const native = Object.hasOwn(resource, 'created_at');
    const prefix = stored || interrupted || (partial && !native);
    if (partial && prefix && !this.rows.size) return new ProjectedAnnotations(false).verify(resource, id);
    if (!Array.isArray(resource.output)) throw new ResponseStreamProtocolError('Missing message output', id);
    const seen = new Set();
    let matched = 0;
    for (const [index, item] of resource.output.entries()) {
      if (!['message', 'reasoning'].includes(item?.type)) continue;
      // Older item projections can contain a type-only marker.
      if (item.type === 'reasoning' && !Object.hasOwn(resource, 'created_at') &&
          !['id', 'content', 'summary', 'status', 'encrypted_content'].some(k => Object.hasOwn(item, k))) continue;
      if (!shortText(item.id, 1024) || seen.has(item.id)) {
        throw new ResponseStreamProtocolError('Invalid or repeated message ID', id);
      }
      seen.add(item.id);
      const snapshot = this.snapshot(item, id);
      const parts = snapshot[3];
      const reasoning = item.type === 'reasoning';
      const closed = item.status === 'completed' || (partial && item.status === 'incomplete');
      const projected = resource.status === 'failed' && !native && !Object.hasOwn(item, 'status');
      if (interrupted && !projected && !['in_progress', 'incomplete', 'completed'].includes(item.status)) {
        throw new ResponseStreamProtocolError(`Invalid ${resource.status} item status`, id);
      }
      if (!interrupted && reasoning && (!closed || !parts.length)) {
        throw new ResponseStreamProtocolError('Invalid terminal reasoning', id);
      }
      if (reasoning && !partial && this.sealed !== (snapshot[2] !== null)) {
        throw new ResponseStreamProtocolError('Unexpected reasoning projection', id);
      }
      const row = this.rows.get(index);
      const speaker = this.speaker(item, id);
      if (!row && (this.suffix || prefix)) continue;
      if (row?.identifier !== item.id || row.speaker !== speaker) {
        throw new ResponseStreamProtocolError('Missing or different message', id);
      }
      matched++;
      const { events } = row;
      const expected = [[['open'], [item.type, item.status == null ? null : 'in_progress', null, []]]];
      let contentIndex = 0, summaryIndex = 0;
      for (const [family, value, annotations] of parts) {
        const n = family === 'summary_text' ? summaryIndex++ : contentIndex++;
        expected.push([['start', n, family], ['', []]]);
        if (family === 'output_text' && (value || annotations.length)) {
          expected.push([['body', n, family], [value, annotations]]);
        } else if (value) expected.push([['delta', n, family], value]);
        const final = [value, annotations];
        if (family === 'summary_text') final.push(item.status === 'incomplete' ? 'incomplete' : null);
        expected.push([['done', n, family], value], [['end', n, family], final]);
      }
      expected.push([['close'], snapshot]);
      const offset = expected.findIndex(([key]) => sameFields(key, events[0][0]));
      const end = offset + events.length;
      if (offset < 0 || (offset && !this.suffix) || end > expected.length || (!prefix && end !== expected.length)) {
        throw new ResponseStreamProtocolError('Missing or extra message event', id);
      }
      for (const [i, [key, value]] of events.entries()) {
        const [wanted, text] = expected[offset + i];
        if (!sameFields(key, wanted)) throw new ResponseStreamProtocolError('Unexpected message event or position', id);
        if (key[0] === 'body') {
          if (value.matches(text, i !== 0, i + 1 < events.length)) continue;
        } else if (key[0] === 'delta') {
          if (matchesSegment(value.join(''), text, i !== 0, i + 1 < events.length)) continue;
        } else if (isDeepStrictEqual(value, text)) continue;
        throw new ResponseStreamProtocolError('Stream differs from message text', id);
      }
    }
    if (matched !== this.rows.size) throw new ResponseStreamProtocolError('Message missing from terminal', id);
  }
}

// A legacy notification or a GET without the original request can still
// carry citations. Bind the supplied positions without requiring a full stream.
class ProjectedAnnotations extends Messages {
  refusals = new Map();

  rememberRefusal(index, position, owner, id) {
    if (!validSequence(index) || index >= 512 || !validSequence(position) || !shortText(owner, 1024)) {
      // An unpositioned diagnostic must never authorize a tool.
      this.refusals.set(null, null);
      return;
    }
    const key = [index, position].join('/');
    const value = {index, position, owner:this.value(owner, id), speaker:this.phases.get(index)?.speaker ?? null};
    if (this.refusals.has(key) && !isDeepStrictEqual(this.refusals.get(key), value)) {
      this.refusals.set(null, null);
    }
    this.refusals.set(key, value);
  }

  *parts(parts, id) {
    if (!Array.isArray(parts)) return;
    for (const [p, part] of parts.entries()) {
      if (part?.annotations == null || (Array.isArray(part.annotations) && !part.annotations.length)) continue;
      const refs = this.annotations(part, this.value(part.text, id), id);
      for (const [n, ref] of refs.entries()) yield [p, n, ref];
    }
  }

  accept(kind, event, id) {
    const { output_index: index, item } = event;
    if (event.agent != null && /^response\.(output_text|refusal|content_part)\./.test(kind)) {
      this.rememberPhase(index, { type: 'message', id: event.item_id }, id, event);
    }
    const save = (owner, position, number, ref) => {
      if (!validSequence(index) || index >= 512 || !validSequence(position) ||
          !validSequence(number) || !shortText(owner, 1024)) {
        throw new ResponseStreamProtocolError('Invalid projected citation position', id);
      }
      const key = [index, position, number].join('/');
      // Older projections omit the speaker. Never forget an explicit one.
      let speaker = this.speaker(event, id);
      if (['response.output_item.added', 'response.output_item.done'].includes(kind)) {
        const nested = this.speaker(item, id);
        if (nested && speaker && nested !== speaker) {
          throw new ResponseStreamProtocolError('Conflicting citation speakers', id);
        }
        speaker ??= nested;
      }
      const value = [this.value(owner, id), ref];
      const previous = this.rows.get(key);
      if (previous && (!isDeepStrictEqual(previous.value, value) ||
          (previous.speaker && speaker && previous.speaker !== speaker))) {
        throw new ResponseStreamProtocolError('Conflicting projected citations', id);
      }
      this.rows.set(key, { value, speaker: previous?.speaker ?? speaker });
    };
    if (kind === 'response.refusal.delta' || kind === 'response.refusal.done') {
      this.rememberRefusal(index, event.content_index, event.item_id, id);
    } else if (kind === 'response.output_text.annotation.added') {
      save(event.item_id, event.content_index, event.annotation_index, this.annotation(event.annotation, id));
    } else if (['response.content_part.added', 'response.content_part.done'].includes(kind)) {
      if (refusalMarker(event.part)) this.rememberRefusal(index, event.content_index, event.item_id, id);
      for (const [, n, ref] of this.parts([event.part], id)) save(event.item_id, event.content_index, n, ref);
    } else if (['response.output_item.added', 'response.output_item.done'].includes(kind) && item?.type === 'message') {
      if (Array.isArray(item.content)) {
        for (const [p, part] of item.content.entries()) {
          if (refusalMarker(part)) this.rememberRefusal(index, p, item.id, id);
        }
      }
      for (const [p, n, ref] of this.parts(item.content, id)) save(item.id, p, n, ref);
    } else return this.phases.size > 0;
    return this.rows.size > 0 || this.phases.size > 0 || this.refusals.size > 0;
  }

  verify(resource, id) {
    if (!['completed', 'incomplete'].includes(resource.status) && !this.rows.size) return;
    let matched = 0;
    if (Array.isArray(resource.output)) {
      const handoff = resource.status === 'completed' && resource.output.some(item => awaitsClient(item));
      if (handoff) {
        if (this.refusals.has(null)) throw new ResponseStreamProtocolError('Unbound projected refusal', id);
        for (const {index, position, owner, speaker} of this.refusals.values()) {
          const item = resource.output[index];
          if (item?.type !== 'message' || item.id !== owner || this.speaker(item, id) !== speaker ||
              !Array.isArray(item.content) || item.content[position]?.type !== 'refusal') {
            throw new ResponseStreamProtocolError('Projected refusal lost or changed', id);
          }
        }
      }
      for (const [i, item] of resource.output.entries()) {
        if (item?.type === 'reasoning' && resource.status === 'completed' &&
            (handoff || ['summary','encrypted_content','status','id'].some(key => Object.hasOwn(item, key)))) {
          this.snapshot(Object.hasOwn(item, 'summary') ? item : {...item, summary:[]}, id);
        }
        if (item?.type !== 'message') continue;
        if (handoff && (Object.hasOwn(item, 'role') || Object.hasOwn(item, 'content'))) {
          this.content({role:'assistant', content:[], ...item}, id);
        }
        for (const [p, n, ref] of this.parts(item.content, id)) {
          const expected = this.rows.get([i, p, n].join('/'));
          if (expected) {
            if (!isDeepStrictEqual(expected.value, [item.id, ref]) ||
                (expected.speaker && this.speaker(item, id) !== expected.speaker)) {
              throw new ResponseStreamProtocolError('Projected citation changed', id);
            }
            matched++;
          }
        }
      }
    }
    if (matched !== this.rows.size) throw new ResponseStreamProtocolError('Projected citation missing from terminal', id);
  }
}

const callTypes = ['function_call', 'custom_tool_call'];
const argEvents = new Map(
  ['function_call_arguments', 'custom_tool_call_input'].flatMap((tag, index) =>
    ['delta', 'done'].map(action => ['response.' + tag + '.' + action, [callTypes[index], action]])));
const sameFields = (a, b) => a.length === b.length && a.every((value, index) => value === b[index]);
const nonempty = value => typeof value === 'string' && value.length > 0;

// Match the native session writers by reserved ID and name. A client
// function with the same name and a normal ID is still a client action.
const managedPrefixes = ['agentop_root_', 'agentop_child_', 'agentskill_', 'agentauto_'];
function managedPrefix(item) {
  if (['function_call', 'function_call_output'].includes(item?.type) && typeof item.id === 'string') {
    return managedPrefixes.find(prefix => item.id.startsWith(prefix));
  }
}

const agentLifecycle = new Set(['multi_agent_close_subagent', 'multi_agent_resume_subagent']);

function managedSnapshot(item, prefix, id) {
  const { type, name, call_id: call } = item;
  const payload = type === 'function_call' ? item.arguments : item.output;
  let valid;
  if (prefix === 'agentskill_') {
    const variant = typeof name === 'string' && /^read_skill_file_([1-9][0-9]{0,4})$/.exec(name);
    valid = name === 'read_skill_file' || (variant && Number(variant[1]) >= 2 && Number(variant[1]) <= 65535);
  } else if (prefix === 'agentauto_') {
    valid = name === 'manage_automation';
  } else {
    valid = agentLifecycle.has(name);
  }
  if (!valid || !shortText(item.id, 256) || item.id === prefix || !shortText(call, 256) ||
      item.status !== 'completed' || typeof payload !== 'string' ||
      ['caller', 'namespace', 'async', 'async_'].some(key => item[key] != null)) {
    throw new ResponseStreamProtocolError('Invalid managed function item', id);
  }
  return [type, item.id, prefix, name, call, payload];
}

function managedCharge(prefix, text, id) {
  let result = jsonObject(text, id, 'managed result');
  if (prefix.startsWith('agentop_')) {
    if (!shortText(result.owner, agentPathBytes) || (result.owner === 'root') !== (prefix === 'agentop_root_') ||
        !/^root(?:\/[A-Za-z0-9_-]{1,64}){0,512}$/u.test(result.owner) ||
        !object(result.result)) throw new ResponseStreamProtocolError('Invalid managed agent result', id);
    result = result.result;
  }
  return Number(Object.keys(result).length !== 1 || result.error !== 'tool_call_budget_exhausted');
}

// Match the native ValidInputName contract for resubmitted tool history.
const toolName = value => shortText(value, 256) && !/[\x00-\x1f\x7f<>]/u.test(value);

function checkCallOrigin(value, id) {
  if (['agent', 'action', 'role'].some(key => Object.hasOwn(value, key))) {
    throw new ResponseStreamProtocolError('Unexpected owner on a client tool call', id);
  }
}

function callOwner(caller, id) {
  if (caller == null || (caller.type === 'direct' && keys(caller, ['type']))) return ['direct', null];
  if (caller.type === 'program' && keys(caller, ['type', 'caller_id']) && shortText(caller.caller_id, 256)) {
    return ['program', caller.caller_id];
  }
  throw new ResponseStreamProtocolError('Invalid tool call identity or payload', id);
}

function callEventIdentity(row, event, id) {
  // Resume can begin at an argument. Later omissions cannot erase an echo.
  checkCallOrigin(event, id);
  const echo = row.echo ??= new Map();
  for (const [index, key] of [[1, 'item_id'], [2, 'call_id'], [3, 'name'], [4, 'namespace']]) {
    if (!Object.hasOwn(event, key)) continue;
    const value = event[key];
    const valid = index < 3 ? shortText(value, 256) : toolName(value) || (key === 'namespace' && value === null);
    if (!valid || (echo.has(index) && echo.get(index) !== value)) {
      throw new ResponseStreamProtocolError('Conflicting tool event identity', id);
    }
    echo.set(index, value);
  }
  if (Object.hasOwn(event, 'async_')) {
    throw new ResponseStreamProtocolError('Ambiguous tool async flag', id);
  }
  if (Object.hasOwn(event, 'async')) {
    if (typeof event.async !== 'boolean' || (echo.has(5) && echo.get(5) !== event.async)) {
      throw new ResponseStreamProtocolError('Conflicting tool event async flag', id);
    }
    echo.set(5, event.async);
  }
  if (Object.hasOwn(event, 'caller')) {
    const caller = callOwner(event.caller, id);
    for (const [i, value] of caller.entries()) {
      if (echo.has(6+i) && echo.get(6+i) !== value) {
        throw new ResponseStreamProtocolError('Conflicting tool event caller', id);
      }
      echo.set(6+i, value);
    }
  }
  const current = row.start ?? row.done?.identity;
  if (current && !matchesCallEcho(row, current)) {
    throw new ResponseStreamProtocolError('Conflicting tool event identity', id);
  }
}

function matchesCallEcho(row, identity) {
  for (const [index, value] of row.echo ?? []) {
    if (identity[index] !== value) return false;
  }
  return true;
}

function callItem(item, id) {
  checkCallOrigin(item, id);
  const { type, call_id, name, namespace, caller, status } = item;
  const [owner, parent] = callOwner(caller, id);
  const data = type === 'function_call' ? item.arguments : item.input;
  if (!shortText(item.id, 256) || !shortText(call_id, 256) || !toolName(name) || typeof data !== 'string' ||
      (Object.hasOwn(item, 'status') && !['in_progress', 'completed', 'incomplete'].includes(status)) ||
      Object.hasOwn(item, type === 'function_call' ? 'input' : 'arguments') ||
      (namespace != null && !toolName(namespace)) || Object.hasOwn(item, 'async_') ||
      (Object.hasOwn(item, 'async') && typeof item.async !== 'boolean') ||
      (owner === 'program' && status != null && status !== 'completed')) {
    throw new ResponseStreamProtocolError('Invalid tool call identity or payload', id);
  }
  return { identity: [type, item.id, call_id, name, namespace ?? null, item.async ?? false, owner, parent],
    data, status, owner };
}

const searchTypes = ['tool_search_call', 'tool_search_output'];
const programTypes = ['program', 'program_output'];
const computerTools = ['computer', 'computer_use_preview'];
const actionTypes = ['apply_patch_call', 'local_shell_call', 'computer_call'];
const directTools = ['function', 'custom', 'apply_patch', 'local_shell', ...computerTools];
const hostedSearch = ['file_search_call', 'web_search_call'];
const webSearchTypes = ['web_search', 'web_search_2025_08_26',
  'web_search_preview', 'web_search_preview_2025_03_11'];
const hostedRunning = [...hostedSearch, 'mcp_call', 'code_interpreter_call', 'shell_call', 'shell_call_output'];
const mcpTypes = ['mcp_list_tools', 'mcp_approval_request', 'mcp_call'];
const hostedTypes = [...hostedRunning, 'mcp_list_tools', 'mcp_approval_request',
  'multi_agent_call', 'multi_agent_call_output'];
const snapshotTypes = [...searchTypes, ...programTypes, ...hostedTypes, ...actionTypes];
const dispatchTypes = [...callTypes, ...snapshotTypes];
const historyCalls = [...callTypes, ...actionTypes];
const historyResults = historyCalls.map(type => type+'_output');
const clientResults = [...historyResults, 'mcp_approval_response'];

function applicationId(key) {
  return shortText(key, 128) && !/[^a-zA-Z0-9_-]/.test(key);
}

function clientKey(type, key) {
  if (type === 'computer_call' || type === 'computer_call_output') return applicationId(key);
  return shortText(key, type === 'mcp_approval_response' ? 1024 : 256);
}

// Interrupted diagnostics can omit a receipt. A denial is still a
// decision and a failed patch need not have an output field.
function returnedClientResult(item) {
  if (!clientResults.includes(item?.type) || managedPrefix(item)) return false;
  const field = item.type === 'mcp_approval_response' ? 'approve' : 'output';
  return Object.hasOwn(item, field) || item.status === 'completed' || item.status === 'failed';
}

// An unfinished call already owns its visible ID. It need not be
// dispatchable and an absent ID does not prove a collision.
function visibleClientId(item) {
  const kind = item?.type;
  let key;
  if (kind === 'mcp_approval_request') key = item.id;
  else if ((historyCalls.includes(kind) && !managedPrefix(item)) ||
           (kind === 'tool_search_call' && item.execution === 'client') ||
           (kind === 'shell_call' && item.environment?.type === 'local')) key = item.call_id;
  return nonempty(key) ? key : null;
}

function* visibleClientIds(output) {
  for (const item of output) {
    const key = visibleClientId(item);
    if (key !== null) yield key;
  }
}

// Calls and messages have dedicated, projection-aware validators. Use the
// published output union for the remaining tags, never the history union.
function otherOutput(item, id) {
  if (!object(item) || !Object.hasOwn(item, 'type') || typeof item.type !== 'string' ||
      !(Object.hasOwn(outputShapes, item.type) || ['multi_agent_call','multi_agent_call_output'].includes(item.type))) {
    throw new ResponseStreamProtocolError('Invalid response output item type', id);
  }
  return !dispatchTypes.includes(item.type) && !managedPrefix(item) && !['message','reasoning'].includes(item.type);
}

function checkOtherOutput(item, id) {
  if (!shortText(item.id, 1024) || !conversationShape(item, outputShapes[item.type]) ||
      (item.type === 'mcp_approval_response' && item.request_id !== item.approval_request_id)) {
    throw new ResponseStreamProtocolError('Invalid supplemental response output', id);
  }
  if (['function_call_output','custom_tool_call_output'].includes(item.type) && !validResultMedia(item.output))
    throw new ResponseStreamProtocolError('Invalid returned tool result media', id);
}

const hostedEvents = new Map();
for (const [tool, steps] of [
  ['file_search_call', ['in_progress', 'searching', 'completed']],
  ['web_search_call', ['in_progress', 'searching', 'completed']],
  ['mcp_call', ['in_progress', 'completed', 'failed']],
  ['mcp_list_tools', ['in_progress', 'completed', 'failed']],
  ['code_interpreter_call', ['in_progress', 'interpreting', 'completed']],
]) {
  for (const step of steps) hostedEvents.set('response.' + tool + '.' + step, [tool, step]);
}
for (const [tool, tag] of [['mcp_call', 'mcp_call_arguments'], ['code_interpreter_call', 'code_interpreter_call_code'],
  ['shell_call', 'shell_call_command'], ['shell_call_output', 'shell_call_output_content']]) {
  for (const step of ['delta', 'done']) hostedEvents.set('response.' + tag + '.' + step, [tool, step]);
}
hostedEvents.set('response.shell_call_command.added', ['shell_call', 'added']);

function mcpDirectory(item, id) {
  const { tools, error = null } = item;
  if (!Array.isArray(tools) || tools.length > 256 ||
      (error != null && (typeof error !== 'string' || tools.length))) {
    throw new ResponseStreamProtocolError('Invalid MCP listing', id);
  }
  const names = new Set();
  const entries = tools.map(tool => {
    const { name, input_schema: schema, description = null, annotations = null } = tool ?? {};
    if (!shortText(name, 256) || names.has(name) || !object(schema) || schema.type !== 'object' ||
        (description != null && typeof description !== 'string') || (annotations != null && !object(annotations))) {
      throw new ResponseStreamProtocolError('Invalid MCP tool definition', id);
    }
    names.add(name);
    for (const key of ['readOnlyHint', 'destructiveHint', 'idempotentHint', 'openWorldHint']) {
      if (annotations && Object.hasOwn(annotations, key) && typeof annotations[key] !== 'boolean') {
        throw new ResponseStreamProtocolError('Invalid MCP tool hint', id);
      }
    }
    // Do not keep mutable SDK objects in the event snapshot.
    return [name, annotations?.readOnlyHint ?? false, declarationSnapshot([schema, description, annotations])];
  });
  return [error, entries];
}

// A stored projection may omit status while keeping a visible result.
function mcpHasResult(item) {
  return item?.type === 'mcp_call' && (['completed','failed'].includes(item.status) ||
    (item.status == null && (item.output != null || item.error != null)));
}

// Internal SDK view conversion shared with the follow-up input-list reader.
// A serialized error is readback data, never a new template declaration.
export function mcpPageItem(item, id) {
  if (item?.type !== 'mcp_call' || typeof item.error !== 'string') return item;
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid MCP receipt', id); };
  if ((item.status != null && item.status !== 'failed') || !shortText(item.error, 4 << 20)) invalid();
  inspectWireNumbers(jsonObject(item.error, id, 'MCP receipt'), invalid);
  return {...item, error:JSON.parse(item.error)};
}

function mcpReceipt(item, id, decision, history = false, projected = false) {
  let { status, output = null } = item;
  let error = item.error ?? null;
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid MCP receipt', id); };
  function parsed(text, result = false) {
    // Check duplicate keys and bounds before comparing to SDK-decoded fields.
    if (!shortText(text, 4 << 20)) invalid();
    const exact = jsonObject(text, id, 'MCP receipt');
    // Only content is compared with the decoded error. The complete
    // original output, including opaque metadata, remains bound as text.
    inspectWireNumbers(result ? exact.content : exact, invalid);
    return JSON.parse(text);
  }
  function digest(value) {
    // Keep a digest instead of retaining a second copy of a potentially large result.
    const sorted = (_, v) => object(v) ? Object.fromEntries(Object.keys(v).sort().map(k => [k, v[k]])) : v;
    try {
      return createHash('sha256').update(JSON.stringify(value, sorted)).digest('hex');
    } catch { invalid(); }
  }
  // Older clients receive an encoded error. Keep the SDK value intact.
  if ((history || status === 'failed') && typeof error === 'string') error = parsed(error);
  if (history) {
    // Bind each projected field independently. Only absence is unknown.
    const known = [Object.hasOwn(item, 'output') ? digest(output) : null,
      Object.hasOwn(item, 'error') ? digest(error) : null];
    // A failed status alone does not distinguish denial from execution.
    let approved = status === 'completed' || output != null ? true : null;
    if (['http_error','mcp_protocol_error'].includes(error?.type)) approved = true;
    if (error?.type === 'mcp_tool_execution_error') {
      const code = error.content?.code;
      if (['mcp_approval_denied','denied'].includes(code)) {
        if (approved) invalid();
        approved = false;
      } else if (Array.isArray(error.content) || nonempty(code)) approved = true;
    }
    return {digest:known, approved};
  }
  if (['in_progress', 'incomplete', 'calling'].includes(status)) {
    if (error != null || output != null || (status === 'calling' && decision === false)) invalid();
    return null;
  }
  if (projected) {
    // Omission leaves one field unknown. Explicit null remains a constraint.
    if (status == null) {
      if (error == null) return;
      status = 'failed';
    }
    if (status === 'completed' && !Object.hasOwn(item,'output') && error == null) return;
    if (status === 'failed' && !Object.hasOwn(item,'error')) {
      if (output == null) return;
      const native = parsed(output,true);
      if (native.isError !== true || !Array.isArray(native.content) || native.content.length > 256 ||
          ['structuredContent','_meta'].some(k => Object.hasOwn(native,k) && !object(native[k]))) invalid();
      return;
    }
    if (status === 'failed' && !Object.hasOwn(item,'output') &&
        error?.type === 'mcp_tool_execution_error' && Array.isArray(error.content)) {
      if (error.content.length > 256) invalid();
      return;
    }
  }
  let denied = false;
  if (status === 'completed') {
    // A successful public result may be plain text.
    if (error != null || typeof output !== 'string') invalid();
  } else if (status === 'failed' && error != null) {
    if (error.type === 'http_error' || error.type === 'mcp_protocol_error') {
      if (!Number.isInteger(error.code) || typeof error.message !== 'string' || output != null) invalid();
      if (error.type === 'http_error' && (error.code < 100 || error.code > 599)) invalid();
    } else if (error.type === 'mcp_tool_execution_error') {
      if (output == null) {
        if (!object(error.content)) invalid();
        denied = ['mcp_approval_denied', 'denied'].includes(error.content.code);
      } else {
        // A known tool-reported failure preserves the native result as well.
        const native = parsed(output, true);
        if (native.isError !== true || !Array.isArray(error.content) || error.content.length > 256 ||
            !isDeepStrictEqual(native.content, error.content) ||
            ['structuredContent', '_meta'].some(k => Object.hasOwn(native, k) && !object(native[k]))) invalid();
      }
    } else invalid();
  } else invalid();
  if (denied && item.approval_request_id == null) {
    throw new ResponseStreamProtocolError('MCP denial lacks approval ID', id);
  }
  if (decision != null && denied !== !decision) {
    throw new ResponseStreamProtocolError('MCP approval differs from receipt', id);
  }
  return [digest(output), digest(error)];
}

function interpreterOutput(item, projection, id) {
  const { status, outputs } = item;
  const complete = ['completed', 'failed'].includes(status);
  if (!complete && outputs != null) throw new ResponseStreamProtocolError('Premature interpreter output', id);
  if (complete && projection && projection.has('code_interpreter_call.outputs') !== (outputs != null)) {
    throw new ResponseStreamProtocolError('Wrong interpreter output visibility', id);
  }
  if (outputs == null) return null;
  if (!Array.isArray(outputs) || outputs.length !== 1) {
    throw new ResponseStreamProtocolError('Invalid interpreter output', id);
  }
  const [entry] = outputs;
  if (!keys(entry, ['type', 'logs']) || entry.type !== 'logs' ||
      (entry.logs !== '' && !shortText(entry.logs, 68 << 10))) {
    throw new ResponseStreamProtocolError('Invalid interpreter logs', id);
  }
  return createHash('sha256').update(entry.logs).digest('hex');
}

function shellRow(row, id) {
  const result = row?.outcome;
  const exit = keys(result, ['type', 'exit_code']) && result.type === 'exit' &&
    validSequence(result.exit_code) && result.exit_code <= 255;
  if (!keys(row, ['stdout', 'stderr', 'outcome']) ||
      ![row.stdout, row.stderr].every(s => s === '' || shortText(s, 4 * 65536)) ||
      codePoints(row.stdout) + codePoints(row.stderr) > 65536 ||
      (!exit && !(keys(result, ['type']) && result.type === 'timeout'))) {
    throw new ResponseStreamProtocolError('Invalid shell command result', id);
  }
  return toolDigest([row.stdout, row.stderr, result.exit_code ?? null], id);
}

function shellOutput(item, id) {
  const { output, max_output_length: limit, status } = item;
  if (!Array.isArray(output) || output.length > 64 || (!output.length && status === 'completed') ||
      (limit != null && (!validSequence(limit) || limit > 2147483647))) {
    throw new ResponseStreamProtocolError('Invalid shell output', id);
  }
  const digests = [];
  let remaining = 65536;
  for (const row of output) {
    digests.push(shellRow(row, id));
    const used = codePoints(row.stdout) + codePoints(row.stderr);
    if (used > remaining || (limit != null && used > limit)) {
      throw new ResponseStreamProtocolError('Shell output exceeded character limit', id);
    }
    remaining -= used;
  }
  return [limit ?? null, digests];
}

function shellEvent(phases, event, step, id) {
  const index = event.command_index;
  if (!validSequence(index) || index >= 64) throw new ResponseStreamProtocolError('Invalid shell result index', id);
  if (!phases.length || phases.at(-1).done !== null) {
    if (phases.length && index !== phases.at(-1).index + 1) {
      throw new ResponseStreamProtocolError('Noncontiguous shell results', id);
    }
    const remaining = phases.at(-1)?.remaining ?? 65536;
    phases.push({ index, stdout: [], stderr: [], done: null, remaining });
  }
  const part = phases.at(-1);
  if (part.index !== index) throw new ResponseStreamProtocolError('Unfinished shell command', id);
  if (step === 'done') {
    if (!Array.isArray(event.output) || event.output.length !== 1) {
      throw new ResponseStreamProtocolError('Expected one shell command result', id);
    }
    part.done = shellRow(event.output[0], id);
    const before = phases.at(-2)?.remaining ?? 65536;
    part.remaining = before - codePoints(event.output[0].stdout) - codePoints(event.output[0].stderr);
    if (part.remaining < 0) throw new ResponseStreamProtocolError('Shell output exceeded character limit', id);
    return part.done;
  }
  const delta = event.delta;
  if (!object(delta) || !Object.keys(delta).length || Object.keys(delta).some(k => !['stdout', 'stderr'].includes(k))) {
    throw new ResponseStreamProtocolError('Invalid shell output channel', id);
  }
  for (const [channel, text] of Object.entries(delta)) {
    if (!shortText(text, 4 * 65536) || codePoints(text) > part.remaining) {
      throw new ResponseStreamProtocolError('Invalid shell output fragment', id);
    }
    part.remaining -= codePoints(text);
    part[channel].push(text);
  }
  return Object.values(delta).join('');
}

function verifyShellEvents(seen, item, digests, begins, ends, id) {
  // Recovered program commands can publish a committed result without deltas.
  const replay = item.caller?.type === 'program';
  const last = seen.at(-1);
  // ShellOutput commits a row on content.done. Only an incomplete item
  // may lose the final uncommitted fragment.
  if (!last && !begins) return;
  const partial = item.status === 'incomplete';
  const tail = partial && last && last.done == null && last.index === item.output.length;
  const complete = last && last.done != null && last.index === item.output.length - 1;
  if ((begins && seen.length && seen[0].index !== 0) ||
      (ends && !(complete || tail || (partial && !last && !item.output.length)))) {
    throw new ResponseStreamProtocolError('Missing shell command output', id);
  }
  for (const [pos, part] of seen.entries()) {
    const index = part.index;
    if (tail && part === last) {
      const used = codePoints(part.stdout.join('')) + codePoints(part.stderr.join(''));
      const prior = item.output.reduce((n, row) => n + codePoints(row.stdout) + codePoints(row.stderr), 0);
      if (used + prior > 65536 || (item.max_output_length != null && used > item.max_output_length)) {
        throw new ResponseStreamProtocolError('Shell fragment exceeded character limit', id);
      }
      continue;
    }
    if (index >= item.output.length || (part.done != null && part.done !== digests[index])) {
      throw new ResponseStreamProtocolError('Shell result differs from terminal', id);
    }
    if (replay && !part.stdout.length && !part.stderr.length) continue;
    for (const field of ['stdout', 'stderr']) {
      if (!matchesSegment(part[field].join(''), item.output[index][field], begins || pos > 0, part.done != null)) {
        throw new ResponseStreamProtocolError('Shell fragment differs from terminal', id);
      }
    }
  }
}

const agentActions = new Set(['list_agents', 'spawn_agent', 'wait_agent', 'send_message',
  'followup_task', 'interrupt_agent']);
const agentToolNames = new Set(Array.from(agentActions, name => 'multi_agent_' + name));
// ResponsesAgentTree can append a slash and a 64-byte leaf per entry.
const agentPathBytes = 'root'.length + 512 * 65;

function agentOwner(value, id) {
  const agent = value?.agent;
  if (agent == null) return null;
  if (!keys(agent, ['agent_name']) || !shortText(agent.agent_name, agentPathBytes)) {
    throw new ResponseStreamProtocolError('Invalid agent identity', id);
  }
  return agent.agent_name;
}

function agentResult(item, id) {
  const parts = item.output;
  const part = parts?.[0];
  if (!Array.isArray(parts) || parts.length !== 1 || part?.type !== 'output_text' ||
      Object.keys(part).some(k => !['type', 'text', 'annotations', 'logprobs'].includes(k)) ||
      ['annotations', 'logprobs'].some(k => Object.hasOwn(part, k) &&
        (!Array.isArray(part[k]) || part[k].length)) || !shortText(part.text, 16 << 20)) {
    throw new ResponseStreamProtocolError('Invalid agent output', id);
  }
  return part.text;
}

function agentCharge(call, item, answers, latest, start, id) {
  const invalid = () => { throw new ResponseStreamProtocolError('Agent result conflicts with call or child answer', id); };
  const { action, agent: { agent_name: owner } } = call;
  const args = jsonObject(call.arguments, id, 'agent arguments');
  const text = agentResult(item, id);
  const result = jsonObject(text, id, 'agent result');
  // The executor checks the budget before running a waiting child.
  // Once that child answered, only its final description can follow.
  if (action === 'wait_agent' && latest.get(args.target) > start &&
      !['completed', 'incomplete'].includes(result.status)) invalid();
  // An invalid request can legitimately receive an executor error.
  if (keys(result, ['error']) && shortText(result.error, 1 << 20)) {
    return text === '{"error":"tool_call_budget_exhausted"}' ? 0 : 1;
  }

  function description(value) {
    const name = value?.agent_name;
    const state = value?.status;
    const finished = state === 'completed' || state === 'incomplete';
    const fields = ['agent_name', 'parent', 'status'];
    if (finished) fields.push('output');
    if (!keys(value, fields) || typeof name !== 'string' || !name.includes('/') ||
        name.slice(0, name.lastIndexOf('/')) !== value.parent ||
        name.split('/').some(leaf => !/^[A-Za-z0-9_-]{1,64}$/.test(leaf)) ||
        !['queued', 'running', 'completed', 'incomplete', 'closed', 'interrupted'].includes(state)) invalid();
    if (finished && (typeof value.output !== 'string' ||
        (answers.has(name) && !isDeepStrictEqual(answers.get(name), [state, value.output])))) invalid();
    return name;
  }

  if (action === 'list_agents') {
    if (!keys(args, []) || !keys(result, ['agents']) || !Array.isArray(result.agents) ||
        result.agents.length > 512 || new Set(result.agents.map(description)).size !== result.agents.length) invalid();
    return 1;
  }
  const expected = action === 'spawn_agent' ? ['name', 'task'] : ['target'];
  if (action === 'followup_task') expected.push('task');
  if (action === 'send_message') expected.push('message');
  if (!keys(args, expected) || Object.values(args).some(v => typeof v !== 'string' || !v)) invalid();
  if (action === 'send_message' && args.target === 'root' && owner !== 'root') {
    if (!keys(result, ['target', 'status']) || result.target !== 'root' || result.status !== 'delivered') invalid();
    return 1;
  }
  const name = description(result);
  const target = action === 'spawn_agent' ? owner + '/' + args.name : args.target;
  if (target !== name || (action !== 'send_message' && !name.startsWith(owner + '/')) ||
      (action === 'spawn_agent' && result.parent !== owner)) invalid();
  if (action === 'spawn_agent' || action === 'followup_task') {
    if (result.status !== 'queued') invalid();
    // A queued turn needs its own message before it can report an answer.
    answers.set(name, null);
  }
  return 1;
}

function hostedInput(item, id) {
  if (item.type === 'mcp_list_tools') return mcpDirectory(item, id);
  if (item.type === 'shell_call') {
    const commands = item.action?.commands;
    if (!Array.isArray(commands) || commands.length > 64 || (!commands.length && item.status === 'completed') ||
        !commands.every(c => c === '' || shortText(c, 65536))) {
      throw new ResponseStreamProtocolError('Invalid shell commands', id);
    }
    return [...commands];
  }
  let text;
  if (['mcp_call', 'mcp_approval_request', 'multi_agent_call'].includes(item.type)) {
    text = item.arguments;
  } else if (item.type === 'code_interpreter_call') {
    text = item.code;
    if (['completed','failed'].includes(item.status) && !shortText(text,65536))
      throw new ResponseStreamProtocolError('Invalid interpreter code',id);
    if (text == null && item.status === 'in_progress') return '';
  } else if (item.type === 'multi_agent_call_output') {
    return createHash('sha256').update(agentResult(item, id)).digest('hex');
  } else return null;
  if (typeof text !== 'string') throw new ResponseStreamProtocolError('Invalid hosted input', id);
  return text;
}

function hostedEvent(row, event, tool, step, id) {
  const identity = [tool, tool === 'shell_call' ? null : event.item_id];
  if ((row.hosted && !sameFields(row.hosted, identity)) || (tool !== 'shell_call' && !shortText(identity[1], 1024))) {
    throw new ResponseStreamProtocolError('Conflicting hosted event', id);
  }
  row.hosted = identity;
  row.snapshot = true;
  const phases = row.phases ??= [];
  if (tool === 'shell_call_output') return shellEvent(phases, event, step, id);
  if (tool === 'shell_call') {
    const index = event.command_index;
    const data = step === 'delta' ? event.delta : event.command;
    if (Object.hasOwn(event, 'item_id') || !validSequence(index) || typeof data !== 'string') {
      throw new ResponseStreamProtocolError('Invalid command event', id);
    }
    phases.push([index, step, data]);
    return data;
  }
  if (step !== 'delta' || phases.at(-1) !== step) phases.push(step);
  if (phases.length > 5) throw new ResponseStreamProtocolError('Excess hosted phases', id);
  if (!['delta', 'done'].includes(step)) return '';
  const field = tool === 'mcp_call' ? 'arguments' : 'code';
  const data = step === 'delta' ? event.delta : event[field];
  if (typeof data !== 'string') throw new ResponseStreamProtocolError('Invalid hosted data', id);
  if (step === 'delta') row.parts.push(data);
  else row.end = data;
  return data;
}

const executionItems = ['shell_call', 'shell_call_output', 'code_interpreter_call'];

function executionStart(snapshot) {
  const [identity, data] = snapshot.payload;
  const initial = snapshot.type === 'code_interpreter_call' ? ['', null]
    : snapshot.type === 'shell_call' ? [] : [data[0], []];
  return { ...snapshot, status: 'in_progress', payload: [identity, initial] };
}

function verifyHosted(row, snapshot, item, id) {
  const { type, status } = snapshot;
  let data = snapshot.payload[1];
  const identity = [type, type === 'shell_call' ? null : snapshot.id];
  if (row.hosted && !sameFields(row.hosted, identity)) {
    throw new ResponseStreamProtocolError('Wrong hosted event identity', id);
  }
  const seen = row.phases ?? [];
  const begins = !!row.start, ends = !!row.done;
  if (type === 'shell_call_output') return verifyShellEvents(seen, item, data[1], begins, ends, id);
  const expected = [];
  if (type === 'shell_call') {
    // Native shell emits each added/delta pair before the ordered done events.
    data.forEach((cmd, i) => expected.push([i, 'added', ''], [i, 'delta', cmd]));
    if (status !== 'incomplete') data.forEach((cmd, i) => expected.push([i, 'done', cmd]));
  } else if (hostedSearch.includes(type)) {
    expected.push('in_progress');
    if (status === 'completed') expected.push('searching', 'completed');
  } else if (type === 'mcp_list_tools') {
    expected.push('in_progress', data[0] == null ? 'completed' : 'failed');
  } else if (type === 'mcp_call' || type === 'code_interpreter_call') {
    expected.push('in_progress');
    if (seen.includes('delta')) expected.push('delta');
    if (type === 'mcp_call') {
      // CloseInterruptedMcp can close an argument fragment directly.
      if (['completed', 'failed'].includes(status)) expected.push('done', status);
      else if (row.end != null) expected.push('done');
    } else {
      expected.push('done', 'interpreting');
      if (status === 'completed') expected.push('completed');
    }
    let initial = begins ? row.start.payload[1] : '';
    if (type === 'code_interpreter_call') {
      data = data[0];
      if (begins) initial = initial[0];
    }
    // A numeric resume can see the code start without output_item.added.
    const anchored = begins || (type === 'code_interpreter_call' && seen.includes('in_progress'));
    if ((row.end != null && row.end !== data) ||
        !matchesSegment(initial + row.parts.join(''), data, anchored, row.end != null || (type === 'mcp_call' && ends))) {
      throw new ResponseStreamProtocolError('Hosted input differs from terminal', id);
    }
  }
  // A suffix can also end early in a same-ID lookup.
  let offset = ends ? expected.length - seen.length : 0;
  if (!begins && !ends && seen.length) offset = expected.findIndex(p => isDeepStrictEqual(p, seen[0]));
  if (offset < 0 || (begins && offset) || !isDeepStrictEqual(expected.slice(offset, offset + seen.length), seen)) {
    throw new ResponseStreamProtocolError('Hosted phases differ from terminal', id);
  }
}

// Freeze dispatch identities without retaining credentials, logs or result bodies.
function hostedIdentity(item, id) {
  let fields = [];
  if (mcpTypes.includes(item.type)) {
    fields = [item.server_label];
    if (item.type !== 'mcp_list_tools') fields.push(item.name);
    if (!fields.every(v => shortText(v, 256))) throw new ResponseStreamProtocolError('Invalid MCP identity', id);
    if (item.type === 'mcp_call' && item.approval_request_id != null) fields.push(item.approval_request_id);
  } else if (item.type === 'code_interpreter_call') {
    fields = [item.container_id];
  } else if (['shell_call', 'shell_call_output'].includes(item.type)) {
    fields = [item.call_id];
    if (item.caller?.type === 'program') {
      if (!keys(item.caller, ['type', 'caller_id']) || !shortText(item.caller.caller_id, 256)) {
        throw new ResponseStreamProtocolError('Invalid shell parent', id);
      }
      fields.push(item.caller.caller_id);
    } else if (item.caller != null && (!keys(item.caller, ['type']) || item.caller.type !== 'direct')) {
      throw new ResponseStreamProtocolError('Invalid shell caller', id);
    }
    if (item.type === 'shell_call') {
      for (const limit of [item.action?.max_output_length, item.action?.timeout_ms]) {
        if (limit != null && (!validSequence(limit) || limit > 2147483647)) {
          throw new ResponseStreamProtocolError('Invalid shell action limit', id);
        }
        fields.push(String(limit ?? null));
      }
      fields.push(item.environment?.type);
      if (item.environment?.type === 'container_reference') fields.push(item.environment.container_id);
      else if (item.environment?.type !== 'local') {
        throw new ResponseStreamProtocolError('Invalid shell environment', id);
      }
    }
  } else if (['multi_agent_call', 'multi_agent_call_output'].includes(item.type)) {
    const payload = item.type === 'multi_agent_call' ? 'arguments' : 'output';
    if (!keys(item, ['type', 'id', 'call_id', 'action', 'agent', payload]) ||
        !agentActions.has(item.action) || !shortText(item.id, 256) || !shortText(item.call_id, 256)) {
      throw new ResponseStreamProtocolError('Invalid agent item', id);
    }
    const owner = agentOwner(item, id);
    if (owner == null) throw new ResponseStreamProtocolError('Invalid hosted tool identity', id);
    return [item.call_id, item.action, owner];
  }
  if (!fields.every(v => shortText(v, 1024))) {
    throw new ResponseStreamProtocolError('Invalid hosted tool identity', id);
  }
  return fields;
}

// An interruption may leave a call open, never a contradictory result.
function checkAgentReceipts(output, id, managed, interrupted) {
  const agents = new Map(), answers = new Map(), latest = new Map();
  for (const [index, item] of output.entries()) {
    const { type, status, call_id: call } = item ?? {};
    if (type === 'message' && item.agent != null) {
      // An unusable child snapshot supersedes any older answer. A
      // receipt may omit the child entirely when waiting on history.
      const name = agentOwner(item, id);
      latest.set(name, index);
      answers.set(name, null);
      if (item.role !== 'assistant' || !Array.isArray(item.content) || item.content.length !== 1) continue;
      const part = item.content[0];
      if (part?.type === 'refusal' && !Object.hasOwn(part, 'text')) answers.set(name, [status, part.refusal]);
      else if (part?.type === 'output_text' && !refusalMarker(part)) answers.set(name, [status, part.text]);
    } else if (type === 'multi_agent_call') {
      if (agents.has(call)) throw new ResponseStreamProtocolError('Duplicate agent call', id);
      agents.set(call, { start: index, source: item });
    } else if (type === 'multi_agent_call_output') {
      const { source, start } = agents.get(call) ?? {};
      if (!source || !isDeepStrictEqual(hostedIdentity(source, id), hostedIdentity(item, id))) {
        throw new ResponseStreamProtocolError('Invalid agent result', id);
      }
      managed.set(index, agentCharge(source, item, answers, latest, start, id));
      agents.set(call, null);
    }
  }
  for (const pending of agents.values()) {
    if (!pending) continue;
    if (!interrupted) throw new ResponseStreamProtocolError('Missing hosted result', id);
    jsonObject(pending.source.arguments, id, 'agent arguments', false);
  }
}

// Count visible work charged by ResponsesExecution, across the whole turn.
function checkNativeBudget(output, limit, id, managed, requiresProgram, conditional, intervals, interrupted) {
  let used = 0, spent = 0, searches = 0, waiting = false;
  const running = new Set();
  const programs = new Set(), exhausted = new Set(), children = new Set();
  // A direct call seen before a hosted item's done event cannot be a
  // continuation after that item. Only use observed stream order.
  let dispatch;
  for (const index of conditional.keys()) {
    const start = intervals.get(index)?.start;
    if (start != null && (dispatch == null || start < dispatch)) dispatch = start;
  }
  for (const [index, item] of output.entries()) {
    // A client dispatch prevents another generation with tools. A server
    // search or program needs to publish its result before a continuation.
    // Freeze the eligible prefix, but keep charging all work.
    if (conditional.size && !waiting) {
      if (!running.size && !searches) spent = used + programs.size - exhausted.size;
      waiting = awaitsClient(item);
      if (dispatch != null && intervals.has(index) && hostedRunning.includes(item?.type)) {
        const { end } = intervals.get(index);
        waiting ||= end == null || end > dispatch;
      }
    }
    if (conditional.has(index)) {
      // A continuation can relax required and remove exhausted native tools.
      const { value, schema, adapter } = conditional.get(index);
      if (spent === 0 || (adapter && spent < limit)) {
        checkSchemaValue(value, schema, id, 'Function arguments differ from declaration');
      }
    }
    used += managed.get(index) ?? 0;
    const { type, status, call_id: call, caller } = item ?? {};
    if (caller?.type === 'program' && [...callTypes, 'shell_call', 'shell_call_output', 'apply_patch_call'].includes(type)) {
      if (!shortText(caller.caller_id, 256)) throw new ResponseStreamProtocolError('Invalid program caller', id);
      children.add(caller.caller_id);
    }
    if (programTypes.includes(type)) {
      // One VM invocation can emit many children and a final result.
      // A resumed invocation may have no new program item.
      if (!shortText(call, 256)) throw new ResponseStreamProtocolError('Invalid program identity', id);
      programs.add(call);
      if (type === 'program') running.add(call);
      else running.delete(call);
      if (type === 'program_output' && status === 'incomplete' &&
          item.result === '{"error":"program_call_budget_exhausted"}') exhausted.add(call);
    } else if ([...hostedSearch, 'tool_search_call'].includes(type)) {
      // Only an unopened cancelled search survives catalog.search.
      if (interrupted && type === 'tool_search_call' && status === 'in_progress') continue;
      if (interrupted && hostedSearch.includes(type) && status === 'failed') {
        used++; // Execution started before the failure was recorded.
        continue;
      }
      if (status === 'completed') used++;
      else if (status !== 'incomplete') throw new ResponseStreamProtocolError('Invalid search terminal', id);
      if (type === 'tool_search_call' && status === 'completed' && item.execution === 'server') searches++;
    } else if (type === 'tool_search_output') {
      searches--;
    } else if (type === 'code_interpreter_call' || type === 'mcp_call') {
      if (interrupted && type === 'mcp_call' && ['incomplete', 'in_progress', 'calling'].includes(status)) continue;
      if (!['completed', 'failed'].includes(status) && !(interrupted && status === 'incomplete')) {
        throw new ResponseStreamProtocolError('Unfinished hosted tool', id);
      }
      // StartPython requires an available slot even if interrupted
      // before dispatch. Program children are charged before publication.
      if (type === 'code_interpreter_call' && /^ci_p_[0-9a-f]{56}$/.test(item.id)) {
        requiresProgram = true; // A resumed child still consumes a VM invocation.
      }
      used++;
    } else if (type === 'mcp_approval_request') {
      used++;
    } else if (type === 'shell_call_output') {
      used++;
    }
  }
  for (const call of exhausted) programs.delete(call);
  for (const parent of children) programs.add(parent);
  const total = used + Math.max(Number(requiresProgram), programs.size);
  if (total > limit) {
    throw new ResponseStreamProtocolError('Native tool call budget exceeded', id);
  }
  return total === limit;
}

// Snapshot identities and dispatch rights. Schemas and credentials stay with
// the application and are never copied into the pending event state.
// Mirror StrictDefaults on a private copy only when the caller omitted strict.
const defaultKeys = new Set([
  'type', 'anyOf', '$defs', '$ref', 'title', 'description', '$comment', '$schema',
  'default', 'examples', 'properties', 'required', 'additionalProperties', 'items',
  'minItems', 'maxItems', 'minLength', 'maxLength', 'pattern', 'format', 'minimum',
  'maximum', 'exclusiveMinimum', 'exclusiveMaximum', 'multipleOf', 'enum', 'const',
]);

function schemaTypes(schema, result = false) {
  // Tool results permit untyped nodes. Generation requires a type or constraint.
  if (Object.hasOwn(schema, 'type')) {
    const types = Array.isArray(schema.type) ? schema.type : [schema.type];
    if (!types.length || new Set(types).size !== types.length ||
        types.some(t => !['object', 'array', 'integer', 'number', 'string', 'boolean', 'null'].includes(t))) {
      return false;
    }
  } else if (!result && !['$ref', 'anyOf', 'enum', 'const'].some(k => Object.hasOwn(schema, k))) return false;
  return true;
}

function searchDefaults(schema, depth = 0, echo = null) {
  if (depth > 64 || !object(schema)) return false;
  const kind = schema.type;
  if (Object.hasOwn(schema, 'properties') || kind === 'object' ||
      (Array.isArray(kind) && kind.includes('object'))) {
    if (Object.hasOwn(schema, 'additionalProperties') && schema.additionalProperties !== false) return false;
    if (echo === 'verify' && (!Object.hasOwn(schema, 'properties') ||
        !Object.hasOwn(schema, 'additionalProperties'))) return false;
    if (!Object.hasOwn(schema, 'properties')) schema.properties = {};
    if (!object(schema.properties)) return false;
    // Persisting the request can reorder object keys. Only a generated
    // required list can use a canonical comparison of all members.
    const keys = Object.keys(schema.properties);
    if (echo) keys.sort();
    if (echo === 'verify' && (!Array.isArray(schema.required) || schema.required.length !== keys.length ||
        !schema.required.every(k => typeof k === 'string') ||
        schema.required.slice().sort().some((key, i) => key !== keys[i]))) return false;
    schema.additionalProperties = false;
    schema.required = keys;
  }
  const child = value => searchDefaults(value, depth + 1, echo);
  for (const key of ['properties', '$defs']) {
    if (Object.hasOwn(schema, key) &&
        (!object(schema[key]) || !Object.values(schema[key]).every(child))) return false;
  }
  // StrictDefaults also visits allOf and oneOf. Only anyOf contributes graph nodes.
  for (const key of ['anyOf', 'allOf', 'oneOf']) {
    if (!Object.hasOwn(schema,key)) continue;
    if (!Array.isArray(schema[key]) || !schema[key].every(child)) return false;
  }
  return !Object.hasOwn(schema,'items') || child(schema.items);
}

const peerFields = [
  ['object', ['properties', 'required', 'additionalProperties']],
  ['array', ['items', 'minItems', 'maxItems']],
  ['string', ['minLength', 'maxLength', 'format', 'pattern']],
];
const numericFields = ['minimum', 'maximum', 'exclusiveMinimum', 'exclusiveMaximum', 'multipleOf'];

function peerKeywords(node, types, id, root, nodes, targets, totals, result) {
  const has = k => Object.hasOwn(node,k);
  for (const [field,value] of Object.entries(node)) {
    if (!defaultKeys.has(field)) return false;
    if (types.length && peerFields.some(([kind,fields]) => !types.includes(kind) && fields.includes(field))) {
      return false;
    }
    if (field === '$ref') {
      let target;
      try { target = schemaRef(root, value, () => { throw new TypeError(); }); }
      catch (error) {
        if (error instanceof TypeError) return false;
        throw error;
      }
      if (!nodes.has(target)) return false;
      targets.set(node,target);
    } else if (field === 'additionalProperties') {
      if (value !== false && !(result && (value === true || object(value)))) return false;
    } else if (field === 'required') {
      if (!Array.isArray(value) || !value.every(k => typeof k === 'string') ||
          new Set(value).size !== value.length) return false;
    } else if (['title','description','$comment','$schema','pattern'].includes(field)) {
      if (typeof value !== 'string') return false;
    } else if (field === 'format') {
      if (!['date','time','date-time','duration','uuid','ipv4','ipv6','email','hostname'].includes(value)) return false;
    } else if (field === 'examples') {
      if (!Array.isArray(value)) return false;
    } else if (numericFields.includes(field)) {
      if (types.length && !types.includes('number') && !types.includes('integer')) return false;
      if (!Number.isFinite(value) || (field === 'multipleOf' && value <= 0)) return false;
    } else if (['minLength','maxLength','minItems','maxItems'].includes(field)) {
      if (!Number.isInteger(value) || value < 0) return false;
      if (value > 2147483647) throw new ResponseStreamProtocolError('Registered tool schema capacity exceeded',id);
    } else if (field === 'enum' || field === 'const') {
      const values = field === 'enum' ? value : [value];
      if (!Array.isArray(values) || !values.length) return false;
      if (field === 'enum') {
        totals.enums += values.length;
        if (totals.enums > 1000) return false;
      }
      const seen = new Set();
      let width = 0;
      for (const item of values) {
        const kind = item === null ? 'null' : Array.isArray(item) ? 'array' : typeof item;
        if (types.length && !types.includes(kind) && !(Number.isInteger(item) && types.includes('integer'))) {
          return false;
        }
        if (typeof item === 'string') width += codePoints(item);
        if (values.length > 1) seen.add(toolDigest(item,id));
      }
      if (values.length > 1 && seen.size !== values.length) return false;
      if (values.length > 250 && width > 15000) return false;
      totals.characters += width;
    }
  }
  if (totals.characters > 120000) return false;
  if (!result && (has('properties') || (types.includes('object') && !has('anyOf') && !has('$ref')))) {
    const properties = node.properties ?? {}, required = node.required ?? [];
    if (node.additionalProperties !== false || required.length !== Object.keys(properties).length ||
        required.some(name => !Object.hasOwn(properties,name))) return false;
  }
  if (!result && types.includes('array') && !['items','anyOf','$ref'].some(has)) return false;
  return !(node.minLength > node.maxLength || node.minItems > node.maxItems);
}

function validSchemaGraph(root, id, result = false) {
  const nodes = new Set(), targets = new Map();
  const capacity = () => { throw new ResponseStreamProtocolError('Registered tool schema capacity exceeded',id); };
  let props = 0;
  const totals = {enums:0,characters:0};

  function collect(node, depth = 0) {
    // Boolean subschemas need distinct identities for reference validation.
    // Only this graph copy uses placeholders. Value checks use the original.
    if (result && typeof node === 'boolean') node = {};
    if (!object(node)) return null;
    if (depth > 64 || nodes.size >= 20000) capacity();
    nodes.add(node);
    // A child capacity error takes precedence over an empty anyOf here.
    for (const key of ['properties','$defs']) {
      if (!Object.hasOwn(node,key)) continue;
      const members = node[key];
      if (!object(members)) return null;
      const names = Object.keys(members);
      if (key === 'properties') {
        props += names.length;
        if (props > 5000) return null;
      }
      for (const name of names) {
        totals.characters += codePoints(name);
        members[name] = collect(members[name],depth+1);
        if (!members[name]) return null;
      }
    }
    if (Object.hasOwn(node,'anyOf')) {
      if (!Array.isArray(node.anyOf) || !node.anyOf.length) return null;
      for (let i = 0; i < node.anyOf.length; ++i) {
        node.anyOf[i] = collect(node.anyOf[i],depth+1);
        if (!node.anyOf[i]) return null;
      }
    }
    if (Object.hasOwn(node,'items')) {
      node.items = collect(node.items,depth+1);
      if (!node.items) return null;
    }
    if (result && object(node.additionalProperties) && !collect(node.additionalProperties,depth+1)) return null;
    return node;
  }

  if (!object(root) || !collect(root)) return false;
  for (const node of nodes) {
    if (!schemaTypes(node,result)) return false;
    const types = Array.isArray(node.type) ? node.type : Object.hasOwn(node,'type') ? [node.type] : [];
    if (!peerKeywords(node,types,id,root,nodes,targets,totals,result)) return false;
  }
  let effective = root;
  const chain = new Set();
  while (targets.has(effective)) {
    if (chain.size >= 64) capacity();
    if (chain.has(effective)) return false;
    chain.add(effective);
    effective = targets.get(effective);
  }
  if (!result && (effective.type !== 'object' || Object.hasOwn(effective,'anyOf'))) return false;
  const active = new Set(), seen = new Map();
  function visit(node, depth) {
    if (active.has(node)) return true;
    if (active.size >= 64) capacity();
    if (depth > (result ? 64 : 10)) return false;
    if (seen.get(node) >= depth) return true;
    seen.set(node, depth);
    active.add(node);
    if (targets.has(node) && !visit(targets.get(node), depth)) return false;
    if (node.anyOf && !node.anyOf.every(n => visit(n, depth))) return false;
    if (node.properties && !Object.values(node.properties).every(n => visit(n, depth + 1))) return false;
    if (node.items && !visit(node.items, depth + 1)) return false;
    if (object(node.additionalProperties) && !visit(node.additionalProperties,depth+1)) return false;
    active.delete(node);
    return true;
  }
  return visit(root, 0);
}

function declarationSchema(value, id, result) {
  // Use a wire copy. Never add defaults to an explicitly submitted contract.
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid registered tool schema',id); };
  let root;
  try {
    root = JSON.parse(JSON.stringify(value, (_,v) => {
      if (typeof v === 'number' && !Number.isFinite(v)) invalid();
      return v;
    }));
  } catch { invalid(); }
  if (!validSchemaGraph(root,id,result)) invalid();
}

function argumentBinding(tool, id) {
  // Derive Responses defaults locally before reading any events. An open
  // child can stop normalization after other nodes have already changed.
  if (tool.strict != null && typeof tool.strict !== 'boolean') {
    throw new ResponseStreamProtocolError('Invalid function strictness', id);
  }
  let params = tool.parameters ?? { type: 'object', properties: {}, additionalProperties: false };
  if (!object(params)) throw new ResponseStreamProtocolError('Invalid function parameters', id);
  // The SDK omits undefined fields and expands shared objects on the wire.
  try {
    params = JSON.parse(JSON.stringify(params, (_, value) => {
      if (typeof value === 'number' && !Number.isFinite(value)) throw new TypeError();
      return value;
    }));
  } catch {
    throw new ResponseStreamProtocolError('Invalid function parameters', id);
  }
  if (!object(params)) throw new ResponseStreamProtocolError('Invalid function parameters', id);
  if (tool.strict == null) {
    const normalized = structuredClone(params);
    if (searchDefaults(normalized) && validSchemaGraph(normalized, id)) {
      return { schema: normalized, advisory: false, strict: true };
    }
  }
  // A failed inference cannot impose new constraints on other declarations.
  return { schema: params, advisory: tool.strict === false, strict: tool.strict === true };
}

// Hash only public constraints. Never retain MCP connection details.
function discoveryPin(tool, id) {
  if (tool.type === 'mcp') {
    return toolDigest([tool.server_description ?? null, tool.allowed_tools ?? null, tool.require_approval ?? null], id);
  }
  if (tool.type !== 'function') return tool.type === 'custom' ? toolDigest(tool.format ?? null, id) : null;
  const { strict, parameters, output_schema } = tool;
  if ((strict != null && typeof strict !== 'boolean') ||
      [parameters, output_schema].some(v => v != null && !object(v))) {
    throw new ResponseStreamProtocolError('Invalid discovered function constraints', id);
  }
  return toolDigest([strict, parameters, output_schema], id);
}

function submittedProjection(tool, id, identity, binding) {
  // Compute the public contract from the original request only.
  const raw = discoveryPin(tool, id);
  if (tool.type !== 'function') return { identity, effective: raw, implicit: false, slim: [] };
  binding ??= argumentBinding(tool, id);
  const implicit = tool.strict == null && binding.strict;
  let { schema } = binding;
  if (implicit) {
    // Only the generated required lists are order independent.
    schema = structuredClone(schema);
    searchDefaults(schema, 0, 'derive');
  }
  const effective = toolDigest([binding.strict, schema, tool.output_schema], id);
  const slim = [raw];
  if (tool.parameters == null && tool.strict == null) {
    const empty = { type: 'object', properties: {}, additionalProperties: false };
    slim.push(toolDigest([null, empty, tool.output_schema], id));
  }
  return { identity, effective, implicit, slim };
}

function returnedProjection(tool, id, identity) {
  const exact = discoveryPin(tool, id);
  let ordered = null;
  if (tool.type === 'function' && tool.strict === true && tool.parameters != null) {
    const schema = structuredClone(tool.parameters);
    if (searchDefaults(schema, 0, 'verify')) ordered = toolDigest([true, schema, tool.output_schema], id);
  }
  return { identity, exact, ordered };
}

function matchesProjection(actual, expected, native) {
  return actual.identity === expected.identity && (actual.exact === expected.effective ||
    (expected.implicit && actual.ordered === expected.effective) ||
    (!native && expected.slim.includes(actual.exact)));
}

function mcpTargetPin(tool, id, echo) {
  // Native declarations retain one target and omit credentials. A redacted
  // request can omit the target. Only keep its digest when supplied.
  // SDK request objects can contain optional keys that JSON.stringify omits.
  const supplied = k => Object.hasOwn(tool, k) && (echo || tool[k] !== undefined);
  if (supplied('async') || (echo && ['authorization', 'headers'].some(supplied))) {
    throw new ResponseStreamProtocolError('Invalid MCP declaration fields', id);
  }
  const targets = ['server_url', 'connector_id', 'tunnel_id'].filter(supplied);
  if (!targets.length) return null;
  const key = targets[0];
  if (targets.length !== 1 || !nonempty(tool[key])) throw new ResponseStreamProtocolError('Invalid MCP target', id);
  return toolDigest([key, tool[key]], id);
}

function toolRows(tools, id, { discovered, schemas, deferredRows, clientTools, echo } = {}) {
  if (!Array.isArray(tools) || tools.length > 128) {
    throw new ResponseStreamProtocolError('Invalid discovery tool list', id);
  }
  const rows = [];
  for (const group of tools) {
    const grouped = group?.type === 'namespace';
    const namespace = grouped ? group.name : null;
    const children = grouped ? group.tools : [group];
    if (grouped && (!nonempty(namespace) || !Array.isArray(children) || !children.length)) {
      throw new ResponseStreamProtocolError('Invalid discovery namespace', id);
    }
    for (const tool of children) {
      const type = tool?.type;
      if (!['function', 'custom', 'mcp'].includes(type)) {
        if (discovered || grouped) throw new ResponseStreamProtocolError('Unexpected discovered tool type', id);
        continue;
      }
      const name = type === 'mcp' ? tool.server_label : tool.name;
      const callers = tool.allowed_callers ?? ['direct'];
      if (!nonempty(name) || (grouped && type === 'mcp') || !Array.isArray(callers) ||
          !callers.length || callers.length > 2 || new Set(callers).size !== callers.length ||
          callers.some(k => !['direct', 'programmatic'].includes(k)) ||
          [tool.async, tool.defer_loading].some(value => value != null && typeof value !== 'boolean')) {
        throw new ResponseStreamProtocolError('Invalid discovery declaration', id);
      }
      // Never take a replacement schema from a server event.
      if (schemas && type === 'function') {
        schemas.set(slot({ name, namespace }), { ...argumentBinding(tool, id), output: tool.output_schema });
      }
      const row = { type, name, namespace, async: tool.async === true, deferred: tool.defer_loading === true,
        direct: callers.includes('direct'), child: callers.includes('programmatic') };
      if (clientTools || discovered || (deferredRows && row.deferred)) {
        if (Object.hasOwn(tool, 'async_') || tool.async === null || tool.defer_loading === null) {
          throw new ResponseStreamProtocolError('Invalid client tool flag', id);
        }
        const groupText = grouped ? group.description ?? null : null;
        const target = type === 'mcp' ? mcpTargetPin(tool, id, echo || discovered) : null;
        const description = type === 'mcp' ? tool.server_description : tool.description;
        const identity = toolDigest([row, groupText, description ?? null], id);
        const projection = echo || discovered ? returnedProjection(tool, id, identity) :
          submittedProjection(tool, id, identity, schemas?.get(slot(row)));
        if (clientTools) clientTools.push([projection, target]);
        if (deferredRows && row.deferred) deferredRows.push([row, projection, target]);
        if (discovered) {
          rows.push([row, projection, target]);
          continue;
        }
      }
      rows.push(row);
    }
  }
  return rows;
}

// Snapshot client proposals without retaining mutable SDK objects or executing actions.
function computerDeclaration(tool, id) {
  if (tool.type === 'computer' && keys(tool,['type'])) return {type:tool.type};
  const {display_width:width,display_height:height} = tool;
  if (tool.type !== 'computer_use_preview' || !keys(tool,['type','environment','display_width','display_height']) ||
      !['windows','mac','linux','ubuntu','browser'].includes(tool.environment) ||
      ![width,height].every(v => Number.isSafeInteger(v) && v > 0)) {
    throw new ResponseStreamProtocolError('Invalid computer tool declaration',id);
  }
  return {type:tool.type,width,height};
}

function computerSnapshot(item, id, catalog) {
  // Keep the ordered batch and pending checks independent of SDK mutations.
  if (!conversationShape(item,outputShapes.computer_call) || !applicationId(item.id) ||
      !applicationId(item.call_id) || (Object.hasOwn(item,'action') && Object.hasOwn(item,'actions'))) {
    throw new ResponseStreamProtocolError('Invalid computer call',id);
  }
  const family = item.action ? 'computer_use_preview' : item.actions ? 'computer' : null;
  const actions = item.action ? [item.action] : item.actions ?? [];
  const checks = item.pending_safety_checks;
  if ((item.status === 'completed' && !actions.length) || checks.some(check => !shortText(check.id,1024)) ||
      new Set(checks.map(check => check.id)).size !== checks.length) {
    throw new ResponseStreamProtocolError('Invalid computer actions or safety checks',id);
  }
  const declared = catalog?.computer;
  if (family && declared && family !== declared.type) {
    throw new ResponseStreamProtocolError('Computer call differs from declaration',id);
  }
  for (const action of actions) {
    if ((action.path && !action.path.length) || (action.type === 'keypress' && !action.keys.length) ||
        action.keys?.some(key => !key) || ['scroll_x','scroll_y'].some(k =>
          Object.hasOwn(action,k) && !Number.isSafeInteger(action[k]))) {
      throw new ResponseStreamProtocolError('Invalid computer action',id);
    }
    for (const {x,y} of action.path ?? (Object.hasOwn(action,'x') ? [action] : [])) {
      if (!Number.isSafeInteger(x) || !Number.isSafeInteger(y) || x < 0 || y < 0 ||
          (declared?.width != null && (x >= declared.width || y >= declared.height))) {
        throw new ResponseStreamProtocolError('Invalid computer coordinates',id);
      }
    }
  }
  const payload = [family,actions.length ? toolDigest(actions,id) : null,checks.length ? toolDigest(checks,id) : null];
  return {type:item.type,id:item.id,parent:null,call:item.call_id,status:item.status,payload};
}

function actionSnapshot(item, id) {
  const { type, call_id: call, status, caller } = item;
  if (!shortText(item.id, 1024) || !shortText(call, 256) ||
      !['in_progress', 'completed', 'incomplete'].includes(status)) {
    throw new ResponseStreamProtocolError('Invalid client action identity', id);
  }
  const text = value => value === '' || (shortText(value, 4 * 1024 * 1024) && !value.includes('\0'));
  let parent = null;
  let payload;
  if (type === 'apply_patch_call') {
    if (caller?.type === 'program') {
      parent = caller.caller_id;
      if (!keys(caller, ['type', 'caller_id']) || !shortText(parent, 256)) {
        throw new ResponseStreamProtocolError('Invalid patch parent', id);
      }
    } else if (caller != null && (!keys(caller, ['type']) || caller.type !== 'direct')) {
      throw new ResponseStreamProtocolError('Invalid patch caller', id);
    }
    const op = item.operation;
    const remove = op?.type === 'delete_file';
    if (!keys(op, remove ? ['type', 'path'] : ['type', 'path', 'diff']) || !op.path || !text(op.path) ||
        !['create_file', 'update_file', 'delete_file'].includes(op.type) || (!remove && !text(op.diff))) {
      throw new ResponseStreamProtocolError('Invalid patch operation', id);
    }
    payload = [op.type, op.path, op.diff ?? null];
  } else {
    const action = item.action;
    const { command, env, timeout_ms: timeout, user, working_directory: cwd } = action ?? {};
    const fields = ['type', 'command', 'env', 'timeout_ms', 'user', 'working_directory'];
    if (caller != null || !object(action) || action.type !== 'exec' ||
        Object.keys(action).some(k => !fields.includes(k)) ||
        !Array.isArray(command) || !command.every(text) || (status === 'completed' && !command[0]) ||
        !object(env) || !Object.entries(env).every(([k, v]) => text(k) && text(v)) ||
        (timeout != null && !Number.isSafeInteger(timeout)) ||
        (user != null && !text(user)) || (cwd != null && !text(cwd))) {
      throw new ResponseStreamProtocolError('Invalid local shell action', id);
    }
    payload = [[...command], { ...env }, timeout ?? null, user ?? null, cwd ?? null];
  }
  return { type, id: item.id, parent, call, status, payload };
}

const programContent = 'q4t_program_content_v1\n';
const pngHeader = Buffer.from('89504e470d0a1a0a0000000d49484452', 'hex');
const pngEnd = Buffer.from('0000000049454e44ae426082', 'hex');

// Only check bytes already present in the published result. No URL resolution.
function programMedia(payload, id) {
  if (!payload.startsWith(programContent)) return;
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid program media', id); };
  function image(url, frame = false) {
    if (typeof url !== 'string') invalid();
    const comma = url.indexOf(',');
    if (comma < 0) invalid();
    const header = url.slice(0, comma);
    const data = canonicalBytes(url.slice(comma + 1), 4 * 1024 * 1024, id, 'program media');
    if (header === 'data:image/png;base64') {
      if (data.length < 45 || !data.subarray(0, pngHeader.length).equals(pngHeader) ||
          (frame && !data.subarray(-pngEnd.length).equals(pngEnd))) invalid();
    } else if (frame) invalid();
    else if (header === 'data:image/jpeg;base64' && data.subarray(0, 3).toString('hex') === 'ffd8ff') return;
    else if (header === 'data:image/gif;base64' && ['GIF87a', 'GIF89a'].includes(data.toString('latin1', 0, 6))) return;
    else invalid();
  }
  const parts = receiptJson(payload.slice(programContent.length), id, 'program media', Array.isArray);
  if (parts.length > 256) invalid();
  const limit = new DecimalToken('86400', invalid);
  for (const part of parts) {
    if (!object(part)) invalid();
    const { type, detail = 'auto' } = part;
    if (type === 'input_text') {
      if (!keys(part, ['type', 'text']) || typeof part.text !== 'string') invalid();
    } else if (type === 'input_image') {
      if (Object.keys(part).some(k => !['type', 'detail', 'image_url'].includes(k)) ||
          !['auto', 'low', 'high', 'original'].includes(detail)) invalid();
      image(part.image_url);
    } else if (type === 'input_video_frames') {
      const { video_frames: frames, video_timestamps: times } = part;
      if (Object.keys(part).some(k => !['type', 'detail', 'video_frames', 'video_timestamps'].includes(k)) ||
          !['auto', 'low', 'high'].includes(detail) || !Array.isArray(frames) || !Array.isArray(times) ||
          frames.length < 2 || frames.length > 16 || frames.length !== times.length) invalid();
      let previous = -1;
      for (const [i, time] of times.entries()) {
        if (!(time instanceof DecimalToken) || time.sign < 0 || time.compare(limit) > 0) invalid();
        const seconds = time.sign ? Number(time.digits + 'e' + time.power) : 0;
        if (seconds <= previous || (time.sign && !seconds)) invalid();
        previous = seconds;
        image(frames[i], true);
      }
    } else invalid();
  }
}

function webHost(value, id) {
  // Match the native normalized form without fetching or rewriting any URL.
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid web search URL', id); };
  if (typeof value !== 'string' || value.length > 8193 || /[^\x21-\x7e]|[#\\]/.test(value)) invalid();
  const match = /^https?:\/\/(\[[0-9a-f:.]+\]|[a-z0-9.-]+)(?::([0-9]+))?\/.*/.exec(value);
  if (!match || (match[2] && !(Number(match[2]) >= 1 && Number(match[2]) <= 65535))) invalid();
  let host = match[1];
  if (host.startsWith('[')) {
    host = host.slice(1, -1);
    if (isIP(host) !== 6) invalid();
  } else {
    if (host.length > 253) invalid();
    host = host.replace(/\.$/, '');
    if (host.split('.').some(label => !label || label.length > 63 ||
        label.startsWith('-') || label.endsWith('-'))) invalid();
  }
  return host;
}

function webLimit(tool, id) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid web search limits', id); };
  const domains = key => {
    const names = tool.filters?.[key] ?? [];
    if (!Array.isArray(names) || names.length > 100) invalid();
    return names.map(name => {
      if (!shortText(name, 253) || /[^A-Za-z0-9.-]/.test(name)) invalid();
      return webHost('https://' + name.toLowerCase() + '/', id);
    });
  };
  const size = tool.search_context_size ?? 'medium';
  const types = tool.search_content_types ?? ['text'];
  const count = tool.image_settings?.max_results ?? 10;
  const caption = tool.image_settings?.caption ?? false;
  if (!['low', 'medium', 'high'].includes(size) || !Array.isArray(types) ||
      !Number.isInteger(count) || count < 1 || count > 128 || typeof caption !== 'boolean') invalid();
  return { preview: tool.type.startsWith('web_search_preview'), pages: { low: 4, medium: 8, high: 16 }[size],
    count: types.includes('image') ? count : 0, caption, text: types.includes('text'),
    allowed: domains('allowed_domains'), blocked: domains('blocked_domains') };
}

function webReceipt(item, id, catalog, projection) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid web search receipt', id); };
  if (!catalog.webLimits.length && catalog.hasInput && catalog.clientCatalogComplete && catalog.knownPrefix) {
    throw new ResponseStreamProtocolError('Undeclared web search', id);
  }
  const { action, status, results } = item;
  const complete = status === 'completed';
  if (!object(action) || !['in_progress', 'searching', 'completed', 'failed', 'incomplete'].includes(status)) invalid();
  const { type, sources, queries, url, pattern } = action;
  const hosts = new Set();
  let command, urls = null, images = null;
  if (type === 'search') {
    if (Object.keys(action).some(k => !['type', 'query', 'queries', 'sources'].includes(k)) ||
        !Array.isArray(queries) || !queries.length || queries.length > 16 || action.query !== queries[0]) invalid();
    let bytes = 0;
    for (const query of queries) {
      if (!shortText(query, 16384) || query.includes('\0')) invalid();
      bytes += Buffer.byteLength(query);
    }
    if (bytes > 16384) invalid();
    command = [type, queries];
    if (projection && projection.has('web_search_call.action.sources') !== (sources != null)) invalid();
    if (sources != null) {
      if (!Array.isArray(sources) || sources.length > 16 || (sources.length && !complete)) invalid();
      urls = [];
      for (const source of sources) {
        if (!keys(source, ['type', 'url']) || source.type !== 'url') invalid();
        hosts.add(webHost(source.url, id));
        urls.push(source.url);
      }
    }
  } else if (type === 'open_page' || type === 'find_in_page') {
    if (!keys(action, type === 'open_page' ? ['type', 'url'] : ['type', 'url', 'pattern'])) invalid();
    hosts.add(webHost(url, id));
    if (type === 'find_in_page' && (!shortText(pattern, 4096) || pattern.includes('\0'))) invalid();
    command = [type, url, pattern ?? null];
  } else invalid();
  const identity = toolDigest(command, id);
  if (!complete) {
    if (results != null) invalid();
    return [identity, null];
  }
  if (projection && projection.has('web_search_call.results') !== (results != null)) invalid();
  let captions = false;
  if (results != null) {
    if (!Array.isArray(results) || results.length > 128) invalid();
    const fields = ['type', 'image_url', 'source_website_url', 'caption', 'thumbnail_url', ...webDimensions];
    images = [];
    for (const image of results) {
      if (image?.type !== 'image_result' || Object.keys(image).some(k => !fields.includes(k))) invalid();
      const { source_website_url: page, image_url: src, caption } = image;
      hosts.add(webHost(page, id));
      hosts.add(webHost(src, id));
      if (urls && !urls.includes(page)) invalid();
      if (caption != null) {
        if (!shortText(caption, 4096) || caption.includes('\0')) invalid();
        captions = true;
      }
      if (image.thumbnail_url != null) webHost(image.thumbnail_url, id);
      if (webDimensions.some(k => image[k] != null && !Number.isSafeInteger(image[k]))) invalid();
      images.push(image);
    }
  }
  // The server groups images by distinct source in page order. Open
  // and find can follow redirects but still return at most one page.
  const origins = [];
  for (const {source_website_url:page} of images ?? []) {
    if (origins.at(-1) !== page) origins.push(page);
  }
  const displayed = new Set(origins);
  if (displayed.size !== origins.length || (type !== 'search' && origins.length > 1)) invalid();
  if (urls !== null) {
    const visible = urls.filter(page => displayed.has(page));
    if (new Set(urls).size !== urls.length || visible.length !== origins.length ||
        visible.some((page,i) => page !== origins[i])) invalid();
  }
  const permits = ({ preview, pages, count, caption, allowed, blocked, text }) => {
    if (catalog.actionChoices && !catalog.actionChoices.some(
      k => webSearchTypes.includes(k) && k.startsWith('web_search_preview') === preview)) return false;
    if (urls?.length > pages || origins.length > pages || images?.length > count || (captions && !caption)) return false;
    // An image-only search never includes a page without an accepted image.
    if (!text && urls && (urls.length > count || (images && urls.length !== origins.length))) return false;
    for (const host of hosts) {
      const matches = domain => host === domain || host.endsWith('.' + domain);
      if ((allowed.length && !allowed.some(matches)) || blocked.some(matches)) return false;
    }
    return true;
  };
  if (catalog.webLimits.length && !catalog.webLimits.some(permits)) invalid();
  return [identity, toolDigest([urls, images], id)];
}

function checkWebCitations(resource, id, catalog) {
  if (!Array.isArray(resource.output) || !resource.output.some(t => t?.type === 'web_search_call')) return;
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid web search citation', id); };
  const urls = new Set();
  let known = catalog.closed && catalog.hasInput && !catalog.priorWeb;
  for (const item of resource.output) {
    if (item?.type === 'web_search_call' && item.status === 'completed') {
      if (item.action.sources == null) known = false; // A prior page can also redirect.
      else for (const source of item.action.sources) urls.add(source.url);
    }
    if (item?.type !== 'message' || !Array.isArray(item.content)) continue;
    for (const part of item.content) {
      if (!Array.isArray(part?.annotations)) continue;
      // Native annotations are grouped by URL. Walk the text in code point order.
      const refs = part.annotations.filter(ref => ref?.type === 'url_citation');
      if (!refs.length) continue;
      const text = part.text;
      if (typeof text !== 'string' || refs.some(ref => !validSequence(ref.start_index))) invalid();
      let point = 0, offset = 0;
      for (const { url, start_index: start, end_index: end } of refs.sort((a, b) => a.start_index - b.start_index)) {
        webHost(url, id);
        const marker = '[source](<' + url.replaceAll('<', '%3C').replaceAll('>', '%3E') + '>)';
        if (!validSequence(end) || end !== start + marker.length || (known && !urls.has(url))) invalid();
        while (point < start && offset < text.length) {
          offset += text.codePointAt(offset) > 0xffff ? 2 : 1;
          point++;
        }
        if (point !== start || !text.startsWith(marker, offset)) invalid();
        point = end;
        offset += marker.length;
      }
    }
  }
}

function searchFileId(value) {
  return typeof value === 'string' && value.length <= 128 && /^file_[a-zA-Z0-9_-]*$/.test(value);
}

function checkFileCitations(resource, id) {
  if (!Array.isArray(resource.output) || !resource.output.some(t => t?.type === 'file_search_call')) return;
  // Redaction hides membership, but cannot rename a file within one response.
  const sources = new Map();
  function remember(file, filename) {
    if (sources.has(file) && sources.get(file) !== filename) {
      throw new ResponseStreamProtocolError('Conflicting file search names', id);
    }
    sources.set(file, filename);
  }
  let hidden = false;
  for (const item of resource.output) {
    if (item?.type === 'file_search_call' && item.status === 'completed') {
      if (item.results == null) hidden = true;
      else for (const row of item.results) {
        remember(row.file_id, row.filename);
      }
    }
    if (item?.type !== 'message' || !Array.isArray(item.content)) continue;
    for (const part of item.content) {
      if (!Array.isArray(part?.annotations)) continue;
      const text = part.text;
      // Native indices count Unicode code points. Scan UTF-16 just once.
      let point = 0, offset = 0;
      for (const ref of part.annotations) {
        if (ref?.type !== 'file_citation') continue;
        const { file_id: file, filename, index: end } = ref;
        if (typeof text !== 'string' || !searchFileId(file) || !shortText(filename, 1024) ||
            !validSequence(end) || end > text.length || (!hidden && !sources.has(file))) {
          throw new ResponseStreamProtocolError('Invalid file search citation', id);
        }
        remember(file, filename);
        const marker = '[file:' + file + ']';
        const start = end - codePoints(marker);
        while (point < start && offset < text.length) {
          offset += text.codePointAt(offset) > 0xffff ? 2 : 1;
          point++;
        }
        if (point !== start || !text.startsWith(marker, offset)) {
          throw new ResponseStreamProtocolError('Invalid file search citation span', id);
        }
        point = end;
        offset += marker.length;
      }
    }
  }
}

function historyOperand(value, invalid) {
  const token = value.rawJSON;
  if (token.length > 16384 || !Number.isFinite(Number(token))) invalid();
  return new DecimalToken(token, invalid);
}

function fileFilter(filter, id, wire = false, local = false) {
  if (filter == null) return () => true;
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid file search filter', id); };
  let nodes = 256, remaining = 65536;
  function compile(spec, depth) {
    if (--nodes < 0 || depth > 16 || !object(spec)) invalid();
    const { type: op = 'eq', key, value } = spec;
    if (op === 'and' || op === 'or') {
      if (!keys(spec, ['type', 'filters']) || !Array.isArray(spec.filters) || spec.filters.length > 256) invalid();
      const children = spec.filters.map(child => compile(child, depth + 1));
      return attrs => op === 'and' ? children.every(test => test(attrs)) : children.some(test => test(attrs));
    }
    if (typeof key !== 'string' || /[\uD800-\uDFFF]/u.test(key) ||
        !['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'in', 'nin'].includes(op) ||
        Object.keys(spec).some(k => !['type', 'key', 'value'].includes(k) && spec[k] !== undefined)) invalid();
    const member = op === 'in' || op === 'nin';
    if (member && (!Array.isArray(value) || value.length > 128)) invalid();
    const cost = 64 + Buffer.byteLength(key);
    remaining -= cost;
    const precise = [];
    for (const scalar of member ? value : [value]) {
      if (member) remaining -= cost;
      if (typeof scalar === 'string') {
        if (/[\uD800-\uDFFF]/u.test(scalar)) invalid();
        remaining -= Buffer.byteLength(scalar);
      } else if (Number.isFinite(scalar)) {
        if (wire && Number.isInteger(scalar) && !Number.isSafeInteger(scalar)) invalid();
        // Charge ordinary retained numbers as well as raw input-page decimals.
        if (wire || local) remaining -= JSON.stringify(scalar).length;
      } else if (local && JSON.isRawJSON?.(scalar)) {
        remaining -= scalar.rawJSON.length;
        precise.push(historyOperand(scalar, invalid));
      } else if (member || typeof scalar !== 'boolean') invalid();
    }
    if (remaining < 0) invalid();
    const members = member ? new Set(value) : null;
    return attrs => {
      if (attrs === null || !Object.hasOwn(attrs, key)) return false;
      const actual = attrs[key];
      const number = precise.length && Number.isFinite(actual) ? new DecimalToken(String(actual), invalid) : null;
      if (member) {
        const found = members.has(actual) || (number !== null && precise.some(v => !number.compare(v)));
        return found === (op === 'in');
      }
      let order;
      if (number) order = number.compare(precise[0]);
      else {
        if (typeof actual !== typeof value) return op === 'ne';
        // Native ordering compares UTF-8 bytes, not UTF-16 code units.
        order = typeof actual === 'string' ? Buffer.compare(Buffer.from(actual), Buffer.from(value)) :
          Number(actual) - Number(value);
      }
      if (op === 'eq') return order === 0;
      if (op === 'ne') return order !== 0;
      if (op === 'gt') return order > 0;
      if (op === 'gte') return order >= 0;
      if (op === 'lt') return order < 0;
      return order <= 0;
    };
  }
  return compile(filter, 0);
}

function fileLimit(tool, id, wire = false, local = false) {
  const limit = tool.max_num_results ?? 10;
  const threshold = tool.ranking_options?.score_threshold ?? 0;
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid file search limits', id); };
  if (!Number.isInteger(limit) || limit < 1 || limit > 50) invalid();
  let passes = score => score >= threshold;
  if (local && JSON.isRawJSON?.(threshold)) {
    const exact = historyOperand(threshold, invalid);
    if (exact.sign < 0 || exact.compare(new DecimalToken('1', invalid)) > 0) invalid();
    passes = score => new DecimalToken(String(score), invalid).compare(exact) >= 0;
  } else if (!Number.isFinite(threshold) || threshold < 0 || threshold > 1) {
    invalid();
  }
  const empty = Array.isArray(tool.vector_store_ids) && !tool.vector_store_ids.length;
  return [empty ? 0 : limit, passes, fileFilter(tool.filters, id, wire, local)];
}

function vectorQueries(values, invalid) {
  let remaining = 65536;
  if (!Array.isArray(values) || !values.length || values.length > 16) invalid();
  for (const text of values) {
    if (!shortText(text, remaining)) invalid();
    remaining -= Buffer.byteLength(text);
  }
  return [...values];
}

/** Freeze native search constraints. The returned reader takes raw JSON text. */
export function prepareVectorSearch(request) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid vector search request', null); };
  if (!object(request) || Object.keys(request).some(k =>
    !['query','filters','rewrite_query','ranking_options','max_num_results'].includes(k))) invalid();
  const {query, rewrite_query:rewrite = false, ranking_options:ranking = {}} = request;
  const expected = vectorQueries(typeof query === 'string' ? [query] : query, invalid);
  if (typeof rewrite !== 'boolean' || !object(ranking) ||
      Object.keys(ranking).some(k => !['ranker','score_threshold'].includes(k)) ||
      (Object.hasOwn(ranking, 'ranker') && !['none','auto','default-2024-11-15'].includes(ranking.ranker)) ||
      ranking.score_threshold === null || request.max_num_results === null) invalid();
  const [limit, passes, matches] = fileLimit(request, null, true);
  const reject = () => { throw new ResponseStreamProtocolError('Inconsistent vector search page', null); };
  return text => {
    const widths = new Map();
    const exact = receiptJson(text, null, 'vector search', object, true, 18 << 20, widths);
    const page = JSON.parse(text);
    if (!keys(page, ['object','search_query','data','has_more','next_page']) ||
        page.object !== 'vector_store.search_results.page' || page.has_more !== false || page.next_page !== null ||
        !Array.isArray(page.data) || page.data.length > limit) reject();
    const queries = vectorQueries(page.search_query, reject);
    if (queries.length !== expected.length || (!rewrite && queries.some((q,i) => q !== expected[i]))) reject();
    // Lower bounds for corpus admission and ranking, using only visible hits.
    let previous = 1, lastFile = '', corpus = 16 << 20;
    let ranking = corpus - queries.reduce((sum, q) => sum + Buffer.byteLength(q), 0);
    const seen = new Map();
    for (const [index, row] of page.data.entries()) {
      if (!keys(row, ['file_id','filename','score','attributes','content'])) reject();
      const {file_id:file, filename, score, attributes, content} = row;
      const raw = exact.data[index];
      if (!searchFileId(file) || file.length === 5 || !shortText(filename, 1024) ||
          !Number.isFinite(score) || score <= 0 || score > previous || !passes(score) ||
          (score === previous && file < lastFile) ||
          (raw.score.compare(new DecimalToken(String(score), reject)) && raw.score.compare(nativeDouble(score, reject)))) reject();
      previous = score;
      lastFile = file;
      const metadata = file.length + Buffer.byteLength(filename) + 64; // chunk digest
      ranking -= metadata;
      corpus -= metadata;
      if (attributes === null) {
        corpus -= 4;
      } else {
        if (!object(attributes) || Object.keys(attributes).length > 16) reject();
        corpus -= 2 + Math.max(0, Object.keys(attributes).length - 1);
        for (const [key, value] of Object.entries(attributes)) {
          if ([...key].length > 64) reject();
          ranking -= Buffer.byteLength(key) + 64;
          corpus -= Buffer.byteLength(JSON.stringify(key)) + 1;
          if (typeof value === 'number') {
            if (!Number.isFinite(value) || (Number.isInteger(value) && !Number.isSafeInteger(value)) ||
                raw.attributes[key].compare(new DecimalToken(String(value), reject))) reject();
            corpus -= widths.get(raw.attributes[key]);
            ranking -= widths.get(raw.attributes[key]);
          } else {
            if (typeof value !== 'boolean' && !(typeof value === 'string' && [...value].length <= 512)) reject();
            corpus -= Buffer.byteLength(JSON.stringify(value));
            if (typeof value === 'string') ranking -= Buffer.byteLength(value);
          }
        }
      }
      if (!matches(attributes)) reject();
      // Multiple chunks of the same file share one metadata snapshot.
      const identity = [filename, attributes];
      if (seen.has(file) && !isDeepStrictEqual(seen.get(file), identity)) reject();
      seen.set(file, identity);
      if (!Array.isArray(content) || content.length !== 1 || !keys(content[0], ['type','text']) ||
          content[0].type !== 'text' || !shortText(content[0].text, Math.min(corpus, ranking))) reject();
      const size = Buffer.byteLength(content[0].text);
      ranking -= size;
      corpus -= size;
    }
    return page;
  };
}

function fileReceipt(item, id, catalog, visible) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid file search receipt', id); };
  if (!catalog.fileLimits.length && catalog.hasInput && catalog.clientCatalogComplete && catalog.knownPrefix) {
    throw new ResponseStreamProtocolError('Undeclared file search', id);
  }
  const { status, queries, results } = item;
  if (!Array.isArray(queries) || queries.length > 16) invalid();
  let queryBytes = 0;
  for (const query of queries) {
    if (!shortText(query, 65536)) invalid();
    queryBytes += Buffer.byteLength(query);
  }
  if (queryBytes > 65536) invalid();
  if (status !== 'completed') {
    if (results != null || (status === 'in_progress' && queries.length)) invalid();
    if (status === 'in_progress') return null;
  } else if (!queries.length || (visible != null && visible !== (results != null))) invalid();
  let rows = null;
  if (results != null) {
    if (!Array.isArray(results) || results.length > 50) invalid();
    rows = [];
    let remaining = 16 << 20, minimum = 1;
    const bounded = (value, max) => typeof value === 'string' && value.length <= max * 2 &&
      !/[\uD800-\uDFFF]/u.test(value) && [...value].length <= max;
    for (const row of results) {
      if (!keys(row, ['file_id', 'filename', 'text', 'score', 'attributes'])) invalid();
      const { file_id: file, filename, score, attributes, text } = row;
      if (!searchFileId(file) ||
          !shortText(filename, 1024) || !Number.isFinite(score) || score < 0 || score > 1 ||
          !shortText(text, remaining)) invalid();
      if (attributes !== null) {
        if (!object(attributes) || Object.keys(attributes).length > 16) invalid();
        for (const [key, value] of Object.entries(attributes)) {
          if (!bounded(key, 64) || !(bounded(value, 512) || Number.isFinite(value) ||
              typeof value === 'boolean')) invalid();
        }
      }
      remaining -= Buffer.byteLength(text);
      minimum = Math.min(minimum, score);
      rows.push([file, filename, score, attributes, createHash('sha256').update(text).digest('hex')]);
    }
    // The result has no declaration index. A single tool must explain all rows.
    if (catalog.fileLimits.length && !catalog.fileLimits.some(
      ([limit, passes, matches]) =>
        rows.length <= limit && passes(minimum) && rows.every(row => matches(row[3])))) invalid();
  }
  return createHash('sha256').update(JSON.stringify([queries, rows], sortedKeys)).digest('hex');
}

function snapshotItem(item, id, catalog, projection) {
  const { type, execution, status } = item;
  const call = item.call_id ?? null;
  if (type === 'computer_call') return computerSnapshot(item,id,catalog);
  if (actionTypes.includes(type)) return actionSnapshot(item, id);
  if (hostedTypes.includes(type)) {
    if (!shortText(item.id, 1024) || (!hostedRunning.includes(type) && status != null)) {
      throw new ResponseStreamProtocolError('Invalid hosted snapshot', id);
    }
    let data;
    if (['multi_agent_call', 'multi_agent_call_output'].includes(type) && !catalog.agentEnabled) {
      throw new ResponseStreamProtocolError('Undeclared multi-agent action', id);
    }
    if (type === 'file_search_call') {
      data = fileReceipt(item, id, catalog, projection?.has('file_search_call.results'));
    } else if (type === 'web_search_call') data = webReceipt(item, id, catalog, projection);
    else if (type === 'shell_call_output') data = shellOutput(item, id);
    else if (type === 'code_interpreter_call') data = [hostedInput(item, id), interpreterOutput(item, projection, id)];
    else data = hostedInput(item, id);
    if (type === 'shell_call' || type === 'code_interpreter_call') catalog.verifyContainer(item, id);
    const payload = [hostedIdentity(item, id), data];
    return { type, id: item.id, call: null, status: status ?? null, payload };
  }
  if (programTypes.includes(type)) {
    if (!shortText(item.id, 1024) || !shortText(call, 256)) {
      throw new ResponseStreamProtocolError('Invalid program identity', id);
    }
    if (type === 'program') {
      const { code, fingerprint } = item;
      if (status != null || (code !== '' && !shortText(code, 65536)) ||
          code.includes('\0') || !shortText(fingerprint, 4 * 1024 * 1024)) {
        throw new ResponseStreamProtocolError('Invalid program snapshot', id);
      }
      return { type, id: item.id, call, code, fingerprint };
    }
    if (!['completed', 'incomplete'].includes(status) ||
        (item.result !== '' && !shortText(item.result, 4 * 1024 * 1024))) {
      throw new ResponseStreamProtocolError('Invalid program result', id);
    }
    programMedia(item.result, id);
    return { type, id: item.id, call, status, result: item.result };
  }
  if (!shortText(item.id, 1024) || !['server', 'client'].includes(execution) ||
      (execution === 'server' ? call != null : !shortText(call, 256))) {
    throw new ResponseStreamProtocolError('Invalid tool search identity', id);
  }
  let payload;
  if (type === 'tool_search_output') {
    payload = toolRows(item.tools, id, { discovered: true });
  } else {
    try {
      if (!Object.hasOwn(item, 'arguments') || (execution === 'server' && !object(item.arguments)) ||
          !storedToolJson(item.arguments)) throw new TypeError();
      payload = declarationSnapshot(item.arguments);
    } catch {
      throw new ResponseStreamProtocolError('Invalid tool search arguments', id);
    }
  }
  return { type, id: item.id, execution, call, status, payload };
}

const slot = row => JSON.stringify([row.namespace, row.name]);

// Freeze only the public name set and read-only choice.
function mcpFilter(value, id, allowList = false) {
  const list = allowList && Array.isArray(value);
  const names = list ? value : value?.tool_names;
  const flag = value?.read_only;
  if ((value != null && !list && !object(value)) || (flag != null && typeof flag !== 'boolean') ||
      (names != null && (!Array.isArray(names) || names.length > 256 || names.some(n => !shortText(n, 256))))) {
    throw new ResponseStreamProtocolError('Invalid MCP filter', id);
  }
  const allowed = names == null ? null : new Set(names);
  return (name, hint) => (!allowed || allowed.has(name)) && (flag == null || hint == null || flag === hint);
}

class McpPolicy {
  constructor(tool, id) {
    // OpenCatalog compares targets. SamePolicy compares non-null rules.
    this.target = mcpTargetPin(tool, id, false);
    this.rules = toolDigest([tool.allowed_tools, tool.allowed_callers, tool.require_approval], id);
    this.allowed = mcpFilter(tool.allowed_tools, id, true);
    const callers = tool.allowed_callers ?? ['direct'];
    this.direct = callers.includes('direct');
    const names = Array.isArray(tool.allowed_tools) ? tool.allowed_tools : tool.allowed_tools?.tool_names;
    this.selectable = this.direct && (names == null || names.length > 0);
    this.programmatic = callers.includes('programmatic');
    const mode = tool.require_approval;
    if (mode === 'never') this.never = mcpFilter(null, id);
    else if (mode != null && mode !== 'always') {
      if (!object(mode)) throw new ResponseStreamProtocolError('Invalid MCP approval mode', id);
      if (mode.always != null) this.always = mcpFilter(mode.always, id);
      if (mode.never != null) this.never = mcpFilter(mode.never, id);
    }
  }
  differs(other) {
    return this.rules !== other.rules ||
      (this.target != null && other.target != null && this.target !== other.target);
  }
  requiresApproval(name, hint) {
    // ResponsesMcpApprovalRequired prioritizes always and defaults to approval.
    return this.always?.(name, hint) || !this.never?.(name, hint);
  }
}

// Freeze current decisions and any locally available proposals before iteration.
class McpApprovals {
  constructor(input, proposals, id, registered = null) {
    this.decisions = new Map();
    this.bound = registered != null;
    this.expected = new Map();
    this.history = new Map();
    this.itemTargets = new Map();
    this.unassigned = new Map();
    this.echoes = new Map();
    this.proposals = new Map();
    this.receiptTargets = new Set();
    this.fragments = new Map();
    this.settled = new Map();
    this.owners = new Map();
    const items = Array.isArray(input) ? input : [];
    // Only decisions after the last sealed compaction trigger approval work.
    // A later unresolved item reference cannot erase a visible decision.
    for (let i = items.length - 1; i >= 0; --i) {
      const item = items[i];
      if (item?.type === 'compaction' && item.encrypted_content != null) {
        this.bound = true;
        break;
      }
      if (item?.type !== 'mcp_approval_response') continue;
      if (i < registered && proposals == null)
        throw new ResponseStreamProtocolError('Missing independent MCP approval request',id);
      const key = item.approval_request_id;
      if (!shortText(key, 1024) || typeof item.approve !== 'boolean' ||
          (Object.hasOwn(item, 'request_id') && item.request_id !== key) ||
          this.decisions.has(key) || this.decisions.size >= 64) {
        throw new ResponseStreamProtocolError('Invalid or duplicate MCP approval decision', id);
      }
      this.decisions.set(key, item.approve);
    }
    if (this.decisions.size) {
      for (const item of items) {
        if (item?.type === 'mcp_approval_request' && this.decisions.has(item.id)) this.remember(item, id);
      }
    }
    if (proposals != null) {
      if (!Array.isArray(proposals) || proposals.length > 64) {
        throw new ResponseStreamProtocolError('Invalid MCP approval requests', id);
      }
      const supplied = new Set();
      for (const item of proposals) {
        const key = this.remember(item, id);
        if (supplied.has(key)) throw new ResponseStreamProtocolError('Duplicate MCP approval request', id);
        supplied.add(key);
      }
      if (supplied.size !== this.decisions.size) {
        throw new ResponseStreamProtocolError('MCP approval requests differ from decisions', id);
      }
    }
  }
  observe(item, id) {
    // A resolved history item can constrain an echo, but cannot add
    // a live decision or require execution of an old approval.
    const decision = item?.type === 'mcp_approval_response';
    const key = decision ? item.approval_request_id : null;
    if (item?.type === 'mcp_call' && typeof item.approval_request_id === 'string') {
      this.receiptTargets.add(item.approval_request_id);
      if (mcpHasResult(item)) this.rememberReceipt(item, id);
      else {
        const parts = this.fragments.get(item.approval_request_id) ?? [];
        parts.push([item.server_label, item.name, item.arguments, item.status]);
        this.fragments.set(item.approval_request_id, parts);
      }
    }
    if (typeof item?.id === 'string' && !itemReference(item)) {
      const record = decision ? [key,item.reason] : null;
      this.itemTargets.set(item.id, this.itemTargets.has(item.id) ? null : record);
      if (item.type === 'mcp_approval_request') {
        const target = [item.server_label,item.name,item.arguments];
        this.proposals.set(item.id, this.proposals.has(item.id) ? null : target);
      }
    }
    if (!decision || !shortText(key,1024)) return;
    // Only the boolean is shared when a prior terminal is reused. IDs
    // and reasons remain bound to each individual submission.
    if (item.id == null) this.unassigned.set(key, [key,item.reason]);
    const invalid = typeof item.approve !== 'boolean' ||
      (Object.hasOwn(item,'request_id') && item.request_id !== key) ||
      (this.history.has(key) && this.history.get(key) !== item.approve);
    this.history.set(key, invalid ? null : item.approve);
  }
  checkEcho(item, complete, owners, id, output) {
    const {approval_request_id:key, approve, reason} = item;
    if (!this.echoes.size) {
      // Another receipt can expose a proposal even without the parent turn.
      for (const row of output) {
        if (['mcp_call','mcp_approval_response'].includes(row?.type) && typeof row.approval_request_id === 'string') {
          this.receiptTargets.add(row.approval_request_id);
        }
      }
    }
    if (this.receiptTargets.has(item.id) || this.history.has(item.id) ||
        this.expected.has(item.id) || this.proposals.has(item.id) ||
        (reason != null && reason !== '' && !shortText(reason,65536))) {
      throw new ResponseStreamProtocolError('Invalid MCP approval echo', id);
    }
    if (this.history.has(key)) {
      const record = this.itemTargets.has(item.id) ? this.itemTargets.get(item.id) : this.unassigned.get(key);
      if (this.history.get(key) !== approve || !record || record[0] !== key || record[1] !== reason) {
        throw new ResponseStreamProtocolError('Changed MCP approval echo', id);
      }
    } else if (complete || this.decisions.size || owners.has(key) || this.itemTargets.has(item.id)) {
      throw new ResponseStreamProtocolError('Unrelated MCP approval echo', id);
    }
    // A supplemental item can only constrain the actual MCP receipt.
    this.echoes.set(key, approve);
  }
  remember(item, id) {
    if (item?.type !== 'mcp_approval_request' || !this.decisions.has(item.id) ||
        !shortText(item.arguments, 1 << 20)) {
      throw new ResponseStreamProtocolError('Invalid MCP approval request', id);
    }
    jsonObject(item.arguments, id, 'MCP arguments');
    const value = [hostedIdentity(item, id), item.arguments];
    if (this.expected.has(item.id) && !isDeepStrictEqual(this.expected.get(item.id), value)) {
      throw new ResponseStreamProtocolError('Inconsistent MCP approval requests', id);
    }
    this.expected.set(item.id, value);
    return item.id;
  }
  rememberReceipt(item, id) {
    // Repeating a decision returns the durable terminal, regardless of
    // the submitted reason. A projection may omit its result.
    const { id: identifier, approval_request_id: key, status } = item;
    if (typeof identifier === 'string') {
      const prior = this.owners.get(identifier);
      this.owners.set(identifier, prior === undefined || prior === key ? key : null);
    }
    let record = null;
    try {
      const {digest, approved} = mcpReceipt(item, id, undefined, true);
      record = { identifier, label: item.server_label, name: item.name, args: item.arguments, status, digest, approved };
    } catch (error) {
      if (!(error instanceof ResponseStreamProtocolError)) throw error;
    }
    if (this.settled.has(key) && !isDeepStrictEqual(this.settled.get(key), record)) record = null;
    this.settled.set(key, record);
  }
  checkLocal(id, retained = []) {
    // A cancelled response may have no execution to pass to match().
    // Check retained targets without adding them to the live decisions.
    const require = ok => {
      if (!ok) throw new ResponseStreamProtocolError('Conflicting local MCP approval records', id);
    };
    for (const key of [...this.decisions.keys(), ...retained]) {
      const decision = this.decisions.get(key) ?? this.history.get(key);
      require(!this.history.has(key) || (decision != null && this.history.get(key) === decision));
      const targets = [];
      if (this.expected.has(key)) {
        const [target, text] = this.expected.get(key);
        targets.push([...target, text]);
      }
      if (this.proposals.has(key)) {
        require(this.proposals.get(key) != null);
        targets.push(this.proposals.get(key));
      }
      if (this.settled.has(key)) {
        const prior = this.settled.get(key);
        require(prior && (decision == null || prior.approved == null || prior.approved === decision));
        targets.push([prior.label, prior.name, prior.args]);
      }
      // Cut calls attest only an argument prefix. Keep the longest one
      // and require it to agree with every shorter one.
      let prefix = '';
      for (const [label, name, part, status] of this.fragments.get(key) ?? []) {
        require(status !== 'calling' || (decision !== false && this.settled.get(key)?.approved !== false));
        // CallingMcp runs only after the last argument byte.
        targets.push([label, name, status == null || status === 'calling' ? part : null]);
        if (part != null && status != null && status !== 'calling') {
          require(typeof part === 'string' && (part.startsWith(prefix) || prefix.startsWith(part)));
          if (part.length > prefix.length) prefix = part;
        }
      }
      for (let i = 0; i < 3; ++i) {
        const values = targets.map(t => t[i]).filter(v => v != null);
        require(values.every(v => typeof v === 'string' && v === values[0]));
      }
      require(targets.every(([,,text]) => text == null || text.startsWith(prefix)));
    }
  }
  checkReceipt({ id: identifier, status, payload: [identity] }, digest, id) {
    const key = identity[2];
    if (this.owners.has(identifier) && (key == null || this.owners.get(identifier) !== key)) {
      throw new ResponseStreamProtocolError('MCP execution changed approval', id);
    }
    if (this.settled.has(key)) {
      const prior = this.settled.get(key);
      if (!prior || (prior.identifier != null && prior.identifier !== identifier) ||
          (digest != null && ((prior.status != null && prior.status !== status) ||
            prior.digest.some((known, i) => known !== null && known !== digest[i])))) {
        throw new ResponseStreamProtocolError('MCP execution differs from prior receipt', id);
      }
    }
  }
  match([identity, text], id, partial = false) {
    // Native approval results echo the original arguments even after rediscovery.
    const key = identity[2];
    if (key == null) return;
    if ((this.bound || this.decisions.size) && !this.decisions.has(key)) {
      throw new ResponseStreamProtocolError('MCP approval conflicts with request', id);
    }
    if (this.settled.has(key)) {
      const prior = this.settled.get(key);
      if (!prior || (prior.label != null && prior.label !== identity[0]) ||
          (prior.name != null && prior.name !== identity[1]) ||
          (prior.args != null && !(typeof prior.args === 'string' &&
            (partial ? prior.args.startsWith(text) : prior.args === text)))) {
        throw new ResponseStreamProtocolError('MCP execution differs from prior receipt', id);
      }
    }
    if (this.expected.has(key)) {
      const [target, original] = this.expected.get(key);
      if (!sameFields(identity.slice(0, 2), target) || !(partial ? original.startsWith(text) : text === original)) {
        throw new ResponseStreamProtocolError('MCP approval target or arguments changed', id);
      }
    }
    if (this.proposals.has(key)) {
      const prior = this.proposals.get(key);
      if (!prior || (prior[0] != null && prior[0] !== identity[0]) ||
          (prior[1] != null && prior[1] !== identity[1]) ||
          (prior[2] != null && !(typeof prior[2] === 'string' &&
            (partial ? prior[2].startsWith(text) : prior[2] === text)))) {
        throw new ResponseStreamProtocolError('MCP approval conflicts with prior proposal', id);
      }
    }
    // A prior fragment may be the only surviving record of this approval.
    for (const [label, name, part, status] of this.fragments.get(key) ?? []) {
      if ((label != null && label !== identity[0]) || (name != null && name !== identity[1]) ||
          (part != null && !(typeof part === 'string' && (text === part ||
              (partial && part.startsWith(text)) || (status !== 'calling' && text.startsWith(part)))))) {
        throw new ResponseStreamProtocolError('MCP call differs from earlier fragment', id);
      }
    }
    if (this.history.has(key)) {
      const choice = this.history.get(key);
      if (choice === null || (this.decisions.has(key) && this.decisions.get(key) !== choice)) {
        throw new ResponseStreamProtocolError('Ambiguous MCP approval history', id);
      }
      return choice;
    }
    return this.decisions.get(key);
  }
}

const itemReference = item => item?.type === 'item_reference' || (item?.type == null && !item?.role);
// Primary() preserves tool definitions in both the original and the retained
// window. Only a seal without a supplied prefix can hide more declarations.
const opaqueTools = (item, index) => itemReference(item) || (index === 0 && item?.type === 'compaction');

const projectedResult = row => row?.id != null && (
  (row.type === 'function_call_output' && row.call_id == null) ||
  (row.type === 'local_shell_call_output' && !Object.hasOwn(row,'call_id')));

export function originalResult(source, original, id) {
  // Only the saved item can restore the omitted target of a known result.
  if (source?.type === 'local_shell_call_output') {
    if (!object(original) || !shortText(original.call_id,256) || !storedToolJson(original,true) ||
        !isDeepStrictEqual(original,{...source,call_id:original.call_id}) || !responseReference(original))
      throw new ResponseStreamProtocolError('Invalid original local shell result',id);
    return original;
  }
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid original function result', id); };
  if (!object(source) || !object(original) || original.type !== 'function_call_output' ||
      Object.hasOwn(original,'created_by') ||
      !shortText(original.call_id,256) || !['completed','incomplete','in_progress'].includes(original.status) ||
      !storedToolJson(original) ||
      !responseReference(original)) invalid();
  const expected = resultPageItem({...source,call_id:original.call_id},source.id,false);
  if (!isDeepStrictEqual(original,expected)) invalid();
  return original;
}

const historyMessage = row => row?.type == null || row.type === 'message' ||
  (row.type !== 'additional_tools' && Object.hasOwn(row,'role'));

function retainedParts(row, id, projected) {
  if (!historyMessage(row)) return checkInputResult(row, id, true);
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid message in local tool history',id); };
  if (!object(row) || row.type !== 'message' || !applicationId(row.id) ||
      !Object.hasOwn(row,'status') || !Array.isArray(row.content)) invalid();
  // Exact page numbers remain unmodified in the caller's evidence and
  // checkpoint. Only sign and integer positions/bytes matter to the union.
  function view(value, depth = 0, key) {
    if (depth > 9) invalid(); // Through scores, top candidates and their bytes.
    if (JSON.isRawJSON?.(value)) {
      const token = historyOperand(value,invalid);
      const n = Number(value.rawJSON);
      if (key === 'logprob') {
        if (n === 0 && token.sign !== 0) invalid();
        return token.sign;
      }
      if (token.power < 0 || !Number.isSafeInteger(n) || n < 0) invalid();
      return n;
    }
    if (Array.isArray(value)) return value.map(v => view(v,depth+1));
    if (object(value)) return Object.fromEntries(Object.entries(value).map(([k,v]) => [k,view(v,depth+1,k)]));
    return value;
  }
  checkInputMessage(view(row),id,{projected});
  if (!storedToolJson(row,true)) invalid();
  if (Object.hasOwn(row,'agent')) {
    agentOwner(row,id);
    if (!row.content.length) invalid();
  }
}

function toolInputs(request, history, id) {
  let input = request.input;
  if (history == null) return input;
  const require = condition => {
    if (!condition) throw new ResponseStreamProtocolError('Invalid or mismatched local tool history', id);
  };
  const bounded = items => Array.isArray(items) && items.length <= 4096;
  const valid = key => typeof key === 'string' && /^[a-zA-Z0-9_-]{1,128}$/.test(key);
  require(object(history) && Object.keys(history).length &&
    Object.keys(history).every(k => ['referenced_items', 'sealed_prefix', 'inherited', 'program_dispatches'].includes(k)));
  let inherited = [];
  if (Object.hasOwn(history, 'inherited')) {
    // A complete pre-request snapshot, even when empty, names its owner.
    const prior = history.inherited;
    const bound = ['previous_response_id','conversation'].filter(k => request[k] != null);
    require(bound.length === 1 && keys(prior, [bound[0],'items']));
    const [key] = bound;
    const target = key === 'conversation' && object(request[key]) ? request[key].id : request[key];
    require(valid(target) && prior[key] === target && bounded(prior.items));
    inherited = prior.items;
    for (const [index,item] of inherited.entries()) {
      require(!itemReference(item));
      if (item?.type === 'compaction') {
        // A persisted ID must already exist and agree with its envelope.
        require(item.id != null && compactionId(item));
        require(index || Object.hasOwn(history,'sealed_prefix'));
      }
      if (item?.type === 'reasoning' && item.encrypted_content != null) require(applicationId(item.id));
    }
    if (input === undefined) input = [];
    else if (typeof input === 'string') input = [{type:'message',role:'user',content:input}];
  }
  require(bounded(input));
  const references = Object.hasOwn(history, 'referenced_items') ? history.referenced_items : [];
  require(bounded(references));
  const byId = new Map();
  for (const item of references) {
    require(valid(item?.id) && !itemReference(item) && !byId.has(item.id));
    byId.set(item.id, item);
  }
  let resolved = [];
  for (const item of input) {
    if (itemReference(item)) {
      require(byId.has(item?.id) && Object.keys(item).every(k => k === 'type' || k === 'id'));
      resolved.push(byId.get(item.id));
      byId.delete(item.id);
    } else if (projectedResult(item) && byId.has(item.id)) {
      resolved.push(originalResult(item,byId.get(item.id),id));
      byId.delete(item.id);
    } else resolved.push(item);
  }
  require(!byId.size);
  // A bound earlier turn precedes this submission in the server's combined history.
  if (resolved[0]?.type === 'compaction' && !(inherited.length && compactionId(resolved[0]))) {
    require(Object.hasOwn(history, 'sealed_prefix'));
  }
  if (Object.hasOwn(history, 'sealed_prefix')) {
    const saved = history.sealed_prefix;
    require(keys(saved, ['encrypted_content', 'items']) && bounded(saved.items) &&
      saved.items.length && saved.items.length + resolved.length <= 4096);
    for (const item of saved.items) require(!itemReference(item) && item.type !== 'compaction');
    // A reasoning record may restore an omitted leading prefix. A compaction
    // with public items already authenticates its entire prefix.
    // A later turn can inherit the seal itself.
    const visible = [...inherited,...resolved];
    const seal = visible.find(t => t?.type === 'compaction' ||
      (t?.type === 'reasoning' && t.encrypted_content));
    require(seal && (seal.type === 'reasoning' || seal === visible[0]) &&
      typeof saved.encrypted_content === 'string' && saved.encrypted_content &&
      saved.encrypted_content === seal.encrypted_content);
    // Reasoning restores a missing prefix of the whole history. Compaction
    // can restore it only at the start of the public window.
    inherited = [...saved.items, ...inherited];
  }
  require(inherited.length + resolved.length <= 4096);
  // Only an earlier window can already be a projected input page.
  for (const item of references) retainedParts(item,id,false);
  for (const item of inherited) retainedParts(item,id,true);
  resolved = [...inherited, ...resolved];
  const seen = new Set();
  for (const item of resolved) {
    const key = visibleItemId(item);
    if (key == null) continue;
    require(valid(key) && !seen.has(key));
    seen.add(key);
  }
  return resolved;
}

// Only generation_history_ restores the omitted items. Resolve the complete
// history first, then return the persisted input window for page comparison.
export function persistedInputs(request, history, id) {
  let rows = toolInputs(request,history,id);
  if (history?.sealed_prefix) rows = rows.slice(history.sealed_prefix.items.length);
  if (!Array.isArray(rows)) return rows;
  if (rows[0]?.type === 'compaction' && history == null)
    throw new ResponseStreamProtocolError('Missing sealed history',id);
  return rows.map(row => {
    if (row?.type !== 'compaction') return row;
    // ResolveItems takes this identity from the envelope, never from a later page.
    const key = compactionId(row);
    if (!key) throw new ResponseStreamProtocolError('Invalid persisted compaction identity',id);
    return {...row,id:key};
  });
}

// Check the public envelope. Only the service authenticates its contents.
function compactionId(item) {
  const sealed = item.encrypted_content;
  const match = typeof sealed === 'string' && /^q4tc1:([A-Za-z0-9_-]{1,128}):q4t1:(?=[^\r\n\u2028\u2029])/.exec(sealed);
  return match && (item.id == null || item.id === match[1]) ? match[1] : null;
}

function computerChecks(checks) {
  // An unknown pending list is distinct from a known empty list.
  if (checks === undefined) return undefined;
  if (!Array.isArray(checks)) return null;
  const result = new Map();
  for (const check of checks) {
    const details = [check?.code,check?.message];
    if (!shortText(check?.id,1024) || result.has(check.id) ||
        details.some(v => v != null && typeof v !== 'string')) return null;
    result.set(check.id,details);
  }
  return result;
}

function computerConfirmed(item, pending) {
  const actual = computerChecks(item.acknowledged_safety_checks ?? []);
  if (!actual || pending === null) return false;
  if (pending === undefined) return true;
  if (actual.size !== pending.size) return false;
  for (const [key, fields] of actual) {
    const expected = pending.get(key);
    if (!expected || fields.some((v,i) => v != null && v !== expected[i])) return false;
  }
  return true;
}

// Freeze only visible owners. An opaque prefix cannot erase a known key
// or prove that a new key was never executed by the application.
function historicalOwners(input) {
  const owners = new Set(), localAliases = new Set(), priorIds = new Set();
  const resultSources = new Map(), localTargets = new Map();
  function remember(key, client = false) {
    if (!nonempty(key)) return;
    owners.add(key);
    // A visible owner reserves this ID even across gaps.
    if (!client) resultSources.set(key, null);
  }
  if (!Array.isArray(input)) return {owners, localAliases, priorIds, resultSources, localTargets};
  for (const item of input) {
    const identifier = visibleItemId(item);
    if (typeof identifier === 'string') priorIds.add(identifier);
    const client = (historyCalls.includes(item?.type) || historyResults.includes(item?.type))
      && !managedPrefix(item);
    remember(item?.call_id, client);
    if (client && historyCalls.includes(item.type) && nonempty(item.call_id)) {
      const source = {family:item.type+'_output', name:item.name, namespace:item.namespace,
        owner:item.caller == null ? 'direct' : item.caller.type, parent:item.caller?.caller_id ?? null};
      if (item.type === 'computer_call') source.checks = computerChecks(item.pending_safety_checks);
      resultSources.set(item.call_id, resultSources.has(item.call_id) ? null : source);
    }
    if (item?.type === 'local_shell_call') {
      // LocalShellHistory registers both aliases together. Item IDs
      // are not call IDs for the other client action families.
      const aliases = new Set([item.id,item.call_id].filter(nonempty));
      const valid = shortText(item.id,1024) && shortText(item.call_id,256) &&
        ![...aliases].some(alias => localTargets.has(alias));
      for (const alias of aliases) {
        localAliases.add(alias);
        if (localTargets.get(alias) != null) resultSources.set(localTargets.get(alias),null);
        localTargets.set(alias,valid ? item.call_id : null);
      }
    } else if (item?.type === 'local_shell_call_output') {
      localAliases.add(item.call_id ?? item.id);
    }
    if (item?.type === 'mcp_approval_request') remember(item.id);
    if (item?.type === 'mcp_approval_response' || item?.type === 'mcp_call') remember(item.approval_request_id);
    if (mcpHasResult(item)) remember(item.id);
    if (item?.caller?.type === 'program') remember(item.caller.caller_id);
  }
  return {owners, localAliases, priorIds, resultSources, localTargets};
}

function historicalResult(item, id) {
  // Retain neither mutable SDK objects nor inline media. Conversation
  // projections can omit the lifecycle of an interrupted custom result.
  const fields = {};
  for (const key of ['id','call_id','type','name','namespace','status']) {
    if (item[key] != null) fields[key] = item[key];
  }
  if (['function_call_output','computer_call_output'].includes(item.type)) {
    fields.status ??= 'completed';
  }
  let output = item.output, caller = item.caller;
  if (item.type === 'apply_patch_call_output') {
    // Native patch outcomes distinguish absent, null and empty text.
    output = Object.hasOwn(item,'output') ? [item.output] : [];
    caller ??= {type:'direct'};
  } else if (item.type === 'local_shell_call_output') {
    fields.status = toolDigest(Object.hasOwn(item,'status') ? [item.status] : [],id);
  } else if (item.type === 'computer_call_output') {
    // Only the URL may be hidden on read. File identity and the
    // acknowledged safety checks survive every projection.
    if (output?.image_url != null) fields.image_url = toolDigest(output.image_url,id);
    output = [output?.type ?? null,output?.file_id ?? null,item.acknowledged_safety_checks ?? null];
  }
  if (output != null) fields.output = toolDigest(output,id);
  if (caller != null) fields.caller = toolDigest(caller,id);
  return fields;
}

function* resultKeys(item, key) {
  if (nonempty(item.id)) yield 'id:'+item.id;
  if (nonempty(key)) yield 'call_id:'+key;
}

// OpenResponsesPrograms resolves child calls in order. A resolved directory
// proves caller IDs, never the permissions in a program fingerprint.
function pendingProgramChildren(items, id, submitted, knownResults) {
  const start = items.length - (Array.isArray(submitted) ? submitted.length : 0);
  const programs = new Set(items.filter(t => t?.type === 'program').map(t => t.call_id));
  const open = new Map(), owners = new Map();
  // PendingFunctions shares IDs across direct and program tools. Only the
  // prefix ending at the current implicit result affects its inference.
  const seenCalls = new Set();
  let consistent = true;
  for (const [index,item] of items.entries()) {
    const kind = item?.type;
    let call = item?.call_id;
    if (callTypes.includes(kind) && typeof call === 'string' && call) {
      if (seenCalls.has(call)) consistent = false;
      seenCalls.add(call);
    }
    if (kind === 'program') {
      open.set(call, new Set());
      continue;
    }
    if (kind === 'program_output') {
      if (open.get(call)?.size && item.status === 'completed') {
        throw new ResponseStreamProtocolError('Program completed before child result', id);
      }
      open.delete(call);
      continue;
    }
    if (![...historyCalls, ...historyResults, 'shell_call', 'shell_call_output'].includes(kind)) continue;
    if (programs.has(call)) throw new ResponseStreamProtocolError('Program child reuses program ID', id);
    if (item.caller?.type !== 'program') {
      if (owners.has(call)) throw new ResponseStreamProtocolError('Program child caller changed', id);
      continue;
    }
    const parent = item.caller.caller_id;
    if (!shortText(parent, 256) || !open.has(parent)) {
      throw new ResponseStreamProtocolError('Unexpected or ended program in history', id);
    }
    // Resolve fresh results only. A replay lookup preserves the original
    // missing or null field and never repairs incomplete stored history.
    if (call == null && kind === 'function_call_output' && index >= start &&
        item === submitted[index-start] && item.id == null && keys(item.caller,['type','caller_id'])) {
      if (!consistent) throw new ResponseStreamProtocolError('Duplicate tool call before implicit program result', id);
      const matches = [...open.get(parent)].filter(key => {
        const {type, item:child} = owners.get(key);
        if (type === kind && !toolName(child.name)) {
          throw new ResponseStreamProtocolError('Invalid pending program function', id);
        }
        return type === kind &&
          (item.name == null || item.name === child.name) &&
          (item.namespace == null || item.namespace === resultNamespace(kind,child.namespace));
      });
      if (matches.length === 1) {
        call = matches[0];
        const selector = 'call_id:'+call;
        if (knownResults.has(selector)) throw new ResponseStreamProtocolError('Repeated program child result', id);
        knownResults.set(selector,{...historicalResult(item,id),call_id:call});
      }
    }
    if (!shortText(call, 256)) throw new ResponseStreamProtocolError('Invalid program child ID', id);
    const status = item.status ?? 'completed';
    if ([...callTypes, 'apply_patch_call', 'shell_call'].includes(kind)) {
      if (owners.has(call) || status !== 'completed') {
        throw new ResponseStreamProtocolError('Invalid or duplicate program child call', id);
      }
      owners.set(call, { type: kind+'_output', parent, item });
      open.get(parent).add(call);
      continue;
    }
    const owner = owners.get(call);
    if (!open.get(parent).has(call) || owner.type !== kind || owner.parent !== parent) {
      throw new ResponseStreamProtocolError('Unmatched program child result', id);
    }
    if ((item.name != null && item.name !== owner.item.name) ||
        (item.namespace != null && item.namespace !== resultNamespace(kind, owner.item.namespace))) {
      throw new ResponseStreamProtocolError('Program child result identity changed', id);
    }
    if (kind === 'shell_call_output') {
      if (!['completed','incomplete'].includes(status)) {
        throw new ResponseStreamProtocolError('Invalid program shell child status', id);
      }
      // ShellHistory checks hosted rows against the frozen command.
      // Only the input union applies to a client's local result.
      if (owner.item.environment?.type === 'local') {
        const props = conversationNodes[conversationShapes[kind]].properties;
        if (!conversationShape(item.output, props.output) ||
            !conversationShape(item.max_output_length ?? null, props.max_output_length) ||
            item.output.some(row => Object.hasOwn(row, 'created_by'))) {
          throw new ResponseStreamProtocolError('Invalid local program shell result', id);
        }
      }
    } else if (kind === 'apply_patch_call_output') {
      if (!['completed','failed'].includes(item.status) || (item.output != null && typeof item.output !== 'string')) {
        throw new ResponseStreamProtocolError('Invalid program patch child result', id);
      }
    } else {
      const shape = kind === 'function_call_output' ? functionResultShape : conversationNodes[conversationShapes[kind]].properties.output;
      if (status !== 'completed' || !conversationShape(item.output, shape)) {
        throw new ResponseStreamProtocolError('Invalid program child result', id);
      }
    }
    open.get(parent).delete(call);
  }
  // Hosted Shell can finish in this response. The pairing check binds its
  // command contract. A local call needs a client reply.
  const pending = new Set();
  for (const [parent,calls] of open) {
    for (const key of calls) {
      const owner = owners.get(key);
      if (owner.type !== 'shell_call_output' || shellSource(owner.item).owner == null) pending.add(parent);
    }
  }
  return pending;
}

// Follow the native eager, additional_tools and completed search order.
function programDeclaration(programs, identity, id) {
  const [kind, , , name, namespace, asynchronous, , parent] = identity;
  const saved = programs.get(parent)?.get(slot({ name, namespace }));
  if (!saved || saved.row.type !== (kind === 'function_call' ? 'function' : 'custom') ||
      saved.row.async !== asynchronous) {
    throw new ResponseStreamProtocolError('Missing original program declaration', id);
  }
  return saved.binding;
}

// Bind trusted local originals to the pre-request history. Only the
// service can authenticate the sealed program.
function programDispatches(history, catalog, input, id) {
  const require = ok => {
    if (!ok) throw new ResponseStreamProtocolError('Invalid or mismatched original program dispatch', id);
  };
  const proofs = history.program_dispatches;
  require(catalog.programHistoryComplete && catalog.knownPrefix &&
    Array.isArray(proofs) && proofs.length && proofs.length <= 64);
  require(Object.keys(proofs).length === proofs.length);
  // Only a request without a server-side parent can carry all of its
  // history directly in the submitted input.
  const prior = history.inherited?.items ?? input;
  function published(items, parents) {
    const rows = [];
    for (const item of items) {
      if (programTypes.includes(item?.type) && parents.has(item.call_id)) {
        rows.push(snapshotItem(item, id));
      } else if (callTypes.includes(item?.type) && item.caller?.type === 'program' &&
          parents.has(item.caller.caller_id)) {
        const {identity, data} = callItem(item, id);
        rows.push([identity, data]);
      }
    }
    return rows;
  }
  const bound = new Map(), seen = new Set();
  for (let i = 0; i < proofs.length; i++) {
    require(Object.hasOwn(proofs, i));
    const proof = proofs[i];
    const optional = ['tool_history','prompt_version','mcp_approval_requests'];
    require(object(proof) && keys(proof, ['request','response_id','response',
      ...optional.filter(key => Object.hasOwn(proof, key))]));
    const { request, response_id:original, response:reply, tool_history:source,
      prompt_version:version, mcp_approval_requests:approvals } = proof;
    // Only local history may carry exact numeric tokens from a page.
    try {
      require(Object.getPrototypeOf(proof) === Object.prototype && storedToolJson(request) &&
        storedToolJson(reply) && (!Object.hasOwn(proof, 'tool_history') || storedToolJson(source, true)) &&
        (!Object.hasOwn(proof, 'prompt_version') || (object(version) && storedToolJson(version))) &&
        (!Object.hasOwn(proof, 'mcp_approval_requests') || (Array.isArray(approvals) && storedToolJson(approvals, true))));
    } catch { require(false); }
    require(applicationId(original) && original !== id && !seen.has(original) &&
      object(request) && object(reply) && reply.object === 'response' && reply.id === original &&
      reply.status === 'completed' && Array.isArray(reply.tools) &&
      (!Object.hasOwn(proof, 'tool_history') || (object(source) && !Object.hasOwn(source, 'program_dispatches'))));
    seen.add(original);
    if (version) require(reply.prompt?.version === version.version);
    const defaults = version?.definition?.request;
    require(creationSource(request) && Array.isArray(Object.hasOwn(request,'tools') ? request.tools : defaults?.tools));
    // Reuse the terminal contract and its ordered discovery checks. Do
    // not assemble old results or take a declaration from the echo.
    const captured = new Map();
    try {
      readResource(reply, { request, responseId:original, toolHistory:source, promptVersion:version,
        mcpApprovalRequests:approvals }, false, null, null, captured);
    } catch (error) {
      if (!(error instanceof ResponseStreamProtocolError)) throw error;
      // A bad local original must never redirect recovery to that ID.
      throw new ResponseStreamProtocolError('Invalid original program response', id);
    }
    // Keep completed siblings for the history checks, but each original
    // must still have at least one open program.
    require([...captured.keys()].some(parent => !catalog.endedPrograms.has(parent)));
    require([...captured.keys()].every(parent => !bound.has(parent)));
    const initial = published(reply.output, captured);
    require(isDeepStrictEqual(published(prior, captured).slice(0, initial.length), initial));
    for (const [parent, declarations] of captured) bound.set(parent, declarations);
  }

  // Check later calls and submitted results against the sealed slot too.
  const results = new Map();
  for (const item of input) {
    if (item?.caller?.type !== 'program' || !bound.has(item.caller.caller_id)) continue;
    if (callTypes.includes(item.type)) {
      const { identity, data } = callItem(item, id);
      const binding = programDeclaration(bound, identity, id);
      if (binding) {
        const value = jsonObject(data, id, 'function arguments');
        checkSchemaValue(value, binding.schema, id, 'Function arguments differ from declaration');
        results.set(item.call_id, binding.output);
      }
    } else if (item.type === 'function_call_output') {
      checkFunctionResult(item.output, results.get(item.call_id), id);
    }
  }
  for (const parent of catalog.endedPrograms) bound.delete(parent);
  return { dispatches:bound, origins:seen };
}

// A reusable definition must supply its own complete search history.
class SearchHistory {
  constructor(id, closed) {
    this.id = id;
    this.closed = closed;
    this.clients = new Set();
    this.seen = new Set();
    this.returned = new Set();
    this.servers = 0;
  }
  observe(item) {
    const server = item.execution === 'server';
    const call = item.call_id;
    const status = item.status ?? 'completed';
    if ((item.execution != null && !['server','client'].includes(item.execution)) ||
        (server ? call != null : !shortText(call,256) || this.returned.has(call))) {
      throw new ResponseStreamProtocolError('Invalid search history identity', this.id);
    }
    if (item.type === 'tool_search_call') {
      if (!server) {
        if (this.seen.has(call)) throw new ResponseStreamProtocolError('Duplicate client search call', this.id);
        this.seen.add(call);
      }
      if (status === 'completed') {
        if (server) ++this.servers;
        else this.clients.add(call);
      }
      return false;
    }
    if (this.closed && (server ? !this.servers : !this.clients.has(call))) {
      throw new ResponseStreamProtocolError('Orphan search result', this.id);
    }
    if (status === 'in_progress') return false;
    if (server) this.servers = Math.max(0,this.servers-1);
    else {
      this.clients.delete(call);
      this.returned.add(call);
    }
    return status === 'completed';
  }
  finish() {
    if (this.closed && (this.clients.size || this.servers)) {
      throw new ResponseStreamProtocolError('Missing search history result', this.id);
    }
  }
}

class Catalog {
  constructor(request, id, mcpApprovalRequests, toolHistory, registeredOutputs, registered = null) {
    const input = toolInputs(request, toolHistory, id);
    this.priorOwners = historicalOwners(input);
    const tools = Array.isArray(request.tools) ? request.tools : [];
    const visibleTools = request.tools == null || Array.isArray(request.tools);
    this.closed = visibleTools &&
      ['previous_response_id', 'conversation', 'prompt', 'agent', 'session'].every(k => request[k] == null);
    this.shells = shellHistory(input, !this.closed, id);
    this.shellEnv = null;
    if (Array.isArray(input)) {
      if (input.some(opaqueTools)) this.closed = false;
    } else if (input != null && typeof input !== 'string') this.closed = false;
    this.originalSchemas = new Map();
    this.deferred = [];
    const rows = toolRows(tools, id, { schemas: this.originalSchemas, deferredRows: this.deferred });
    // Check the initial namespace including deferred tools. Subsequent
    // discovery and additional_tools can still replace earlier slots.
    const slots = rows.filter(r => r.type !== 'mcp').map(slot);
    if (new Set(slots).size !== slots.length) {
      throw new ResponseStreamProtocolError('Duplicate initial tool declaration', id);
    }
    this.schemas = new Map(this.originalSchemas);
    this.active = rows.filter(r => !r.deferred);
    // A prompt or a prior turn may add other tools. It cannot waive a visible
    // eager declaration at dispatch. Apply later input items in order.
    this.loaded = new Set(this.active.filter(t => t.type !== 'mcp').map(slot));
    // Keep dispatch checks separate from evidence for an output schema.
    const hiddenHistory = request.prompt != null ||
      (['previous_response_id','conversation'].some(k => request[k] != null) && !toolHistory?.inherited) ||
      (Array.isArray(input) && input.some(t => t?.type === 'reasoning' && t.encrypted_content) &&
        !toolHistory?.sealed_prefix);
    this.checkAgentSlots = !hiddenHistory;
    this.managedAgent = request.session != null || request.agent != null;
    const hidden = hiddenHistory || this.managedAgent;
    this.resultSlots = hidden ? new Set() : new Set(this.loaded);
    this.knownPrefix = !hidden;
    this.loadedMcp = new Set(this.active.filter(t => t.type === 'mcp').map(t => t.name));
    this.execution = null;
    this.program = null;
    this.priorPrograms = new Set();
    this.endedPrograms = new Set();
    this.directOnly = true;
    this.fileLimits = [];
    this.webLimits = [];
    this.searchSlots = new Map();
    this.priorWeb = Array.isArray(input) && input.some(
      item => ['web_search_call', 'item_reference'].includes(item?.type));
    this.containers = new Map();
    this.registeredContext = registered != null;
    this.interpreterContainer = null;
    this.actions = new Map();
    this.computer = null;
    this.mcp = new Map();
    this.historyMcp = new Map();
    this.mcpChoices = null;
    this.priorDirectories = new Map();
    this.mcpRequiresProgram = false;
    let own = request.input;
    if ((registered != null || mcpApprovalRequests != null) && Array.isArray(own)) {
      // Resolve only the current submission, excluding inherited decisions.
      const start = input.length - own.length;
      own = input.slice(start);
    }
    this.approvals = new McpApprovals(own,mcpApprovalRequests,id,registered);
    this.hasInput = input != null;
    this.parallel = request.parallel_tool_calls !== false;
    this.forceFirst = request.tool_choice === 'required';
    this.requireDispatch = this.forceFirst || (request.tool_choice?.type != null &&
      (request.tool_choice.type !== 'allowed_tools' || request.tool_choice.mode === 'required'));
    this.constrained = !this.parallel || request.tool_choice?.type != null ||
      ['json_object', 'json_schema'].includes(request.text?.format?.type);
    // A managed session or a prompt can supply its own configuration.
    this.agentEnabled = request.tool_choice !== 'none' && (request.multi_agent?.enabled === true ||
      (!Object.hasOwn(request, 'multi_agent') && !(this.closed && this.hasInput)));
    this.actionChoices = null;
    this.options(tools, id);
    // Server search selects from the initial catalog, even after a history replacement.
    this.initialMcp = new Map(this.mcp);
    this.outgoingMcp = new Map();
    // A projected options object can omit the entire input history.
    if (input == null && (!Array.isArray(request.tools) || this.execution || this.deferred.length)) {
      this.closed = false;
    }
    this.blocked = false;
    this.pending = [];
    const limit = toolCallLimit(request, id);
    this.maxCalls = Math.min(64, limit ?? 64);
    this.knownResults = new Map();
    const inherited = this.knownPrefix && Boolean(toolHistory?.inherited);
    this.programHistoryComplete = this.closed || inherited;
    this.pendingPrograms = new Set();
    if (Array.isArray(input)) {
      this.history(input, id, request.input, registeredOutputs);
      // Input-only projections may carry isolated result IDs for collision checks.
      const complete = this.closed && (this.priorPrograms.size || request.model != null);
      if (this.knownPrefix && (inherited || complete)) {
        this.pendingPrograms = pendingProgramChildren(input, id, request.input, this.knownResults);
      }
    }
    // Trusted inherited items cover the client directory, not the server's
    // private program, shell or MCP state.
    this.clientCatalogComplete = this.closed || (visibleTools && inherited);
    // Check the final history even for tool_choice=none. Only explicit
    // enablement proves that the native planner reserves these names.
    this.reserveAgentNames = request.multi_agent?.enabled === true;
    this.appendAgentTools = this.reserveAgentNames &&
      (['auto','required'].includes(request.tool_choice) ||
       (request.tool_choice === undefined && request.prompt == null));
    this.agentDiscovery = false;
    this.discoveredAgentCustom = false;
    this.checkAgentNames(id);
    if (toolHistory && Object.hasOwn(toolHistory, 'program_dispatches')) {
      const { dispatches, origins } = programDispatches(toolHistory, this, input, id);
      this.dispatches = dispatches;
      this.origins = origins;
    }
    // Sealed programs can continue without redeclaring their MCP servers.
    const noProgram = ![...this.priorPrograms].some(call => !this.endedPrograms.has(call));
    this.mcpVisible = this.closed && noProgram;
    this.boundMcpCatalog = this.clientCatalogComplete && this.knownPrefix && noProgram;
  }
  localResultTarget(item, id) {
    const targets = this.priorOwners.localTargets;
    const prior = this.knownResults.get('id:'+item.id);
    // Only a known legacy projection may use the item ID instead of the target.
    const key = item.id === item.call_id && prior?.legacy ? prior.call_id : item.call_id;
    if ((targets.has(key) && targets.get(key) !== key) ||
        (targets.has(item.id) && targets.get(item.id) !== key)) {
      throw new ResponseStreamProtocolError('Ambiguous historical tool result',id);
    }
    return key;
  }
  checkResultSources(resource, id, projection) {
    // Freeze the known client calls before reading any events. Opaque
    // history can hide a different key, but cannot change a known owner.
    if (!Array.isArray(resource.output)) return;
    // A supplemental client result cannot claim a managed action.
    const current = new Set(resource.status === 'completed' ? [] : visibleClientIds(resource.output));
    for (const item of resource.output) {
      if (item?.type === 'function_call' && managedPrefix(item) && nonempty(item.call_id)) current.add(item.call_id);
    }
    // LocalShellHistory reserves the two aliases only for local results.
    const local = new Set();
    for (const row of resource.output) {
      if (row?.type !== 'local_shell_call') continue;
      if (nonempty(row.id)) local.add(row.id);
      if (nonempty(row.call_id)) local.add(row.call_id);
    }
    const complete = this.hasInput && this.clientCatalogComplete && this.knownPrefix;
    const selected = projection?.has(screenshotUrl);
    for (const item of resource.output) {
      if (resource.status !== 'completed' && !returnedClientResult(item)) continue;
      if (item?.type === 'mcp_approval_response') {
        if (current.has(item.approval_request_id)) {
          throw new ResponseStreamProtocolError('Client action conflicts with result',id);
        }
        this.approvals.checkEcho(item, complete, this.priorOwners.owners, id, resource.output);
      }
      if (!historyResults.includes(item?.type) || managedPrefix(item)) continue;
      if (item.type === 'computer_call_output') checkReturnedScreenshot(item.output, projection, id);
      // Check an existing receipt even when its parent call is hidden.
      let actual, key = item.type === 'local_shell_call_output' ? this.localResultTarget(item,id) : item.call_id;
      if (item.type === 'local_shell_call_output' &&
          (local.has(item.call_id) || local.has(item.id) || local.has(key))) {
        throw new ResponseStreamProtocolError('Local shell action conflicts with result',id);
      }
      for (const selector of resultKeys(item,key)) {
        if (!this.knownResults.has(selector)) continue;
        const prior = this.knownResults.get(selector);
        actual ??= historicalResult(item, id);
        if (item.type === 'local_shell_call_output') actual.call_id = key;
        if (!prior || Object.keys(actual).some(k => Object.hasOwn(prior,k) && actual[k] !== prior[k]) ||
            (selected && prior.image_url != null && actual.image_url == null)) {
          throw new ResponseStreamProtocolError('Changed historical tool result', id);
        }
        // Restore a projected target for validation only. Never add it
        // to the public item or grant dispatch rights from this lookup.
        if (key == null && prior.call_id != null) {
          key = prior.call_id;
          if (!clientKey(item.type,key) || this.knownResults.get('call_id:'+key) !== prior ||
              resource.output.some(t => clientResults.includes(t?.type) &&
                key === (t.type === 'mcp_approval_response' ? t.approval_request_id : t.call_id))) {
            throw new ResponseStreamProtocolError('Ambiguous historical tool result', id);
          }
        }
      }
      if (current.has(key)) throw new ResponseStreamProtocolError('Client action conflicts with result',id);
      const source = this.priorOwners.resultSources.get(key);
      if (item.type === 'computer_call_output' && !computerConfirmed(item,source?.checks)) {
        throw new ResponseStreamProtocolError('Unconfirmed historical tool result',id);
      }
      if (key == null && complete && item.caller?.type === 'program') {
        throw new ResponseStreamProtocolError('Unrelated historical tool result', id);
      }
      if (key == null || (!complete && !this.priorOwners.resultSources.has(key))) continue;
      if (!source || item.type !== source.family ||
          (item.type === 'apply_patch_call_output' && item.caller == null && source.owner !== 'direct') ||
          (item.name != null && item.name !== source.name) ||
          (item.namespace != null && item.namespace !== resultNamespace(item.type, source.namespace)) ||
          (item.caller != null && (item.caller.type !== source.owner ||
            (item.caller.caller_id ?? null) !== source.parent))) {
        throw new ResponseStreamProtocolError('Unrelated historical tool result', id);
      }
    }
  }
  options(tools, id, merge = false) {
    const declared = new Set(), servers = new Set();
    for (const tool of tools) {
      const file = tool?.type === 'file_search';
      if (file || webSearchTypes.includes(tool?.type)) {
        // Match the first exact-type slot replaced by native history.
        const limits = file ? this.fileLimits : this.webLimits;
        const limit = file ? fileLimit(tool, id, false, merge) : webLimit(tool, id);
        const slot = this.searchSlots.get(tool.type);
        if (merge && slot !== undefined) limits[slot] = limit;
        else {
          if (slot === undefined) this.searchSlots.set(tool.type, limits.length);
          limits.push(limit);
        }
      }
      if (tool?.type === 'mcp') {
        if (!shortText(tool.server_label, 256) || servers.has(tool.server_label)) {
          throw new ResponseStreamProtocolError('Invalid or duplicate MCP label', id);
        }
        servers.add(tool.server_label);
        this.mcp.set(tool.server_label, new McpPolicy(tool, id));
        if (merge) this.historyMcp.set(tool.server_label, this.mcp.get(tool.server_label));
      }
      if (tool?.type === 'code_interpreter') {
        // A history update can replace a fixed binding with auto.
        this.containers.set('code_interpreter_call', typeof tool.container === 'string' ? tool.container : null);
        // History is bound before this turn's direct invocations.
        this.interpreterContainer = null;
      } else if (tool?.type === 'shell') {
        const container = tool.environment?.type === 'container_reference' ? tool.environment.container_id : null;
        this.shellEnv = { local: tool.environment?.type === 'local', container };
        this.shellContainer = null;
        this.containers.set('shell_call', container);
      }
      if (computerTools.includes(tool?.type)) {
        if (declared.has('computer') || (this.computer && this.computer.type !== tool.type)) {
          throw new ResponseStreamProtocolError('Duplicate computer tool',id);
        }
        declared.add('computer');
        this.computer = computerDeclaration(tool,id);
        this.actions.set(tool.type,['direct']);
      }
      if (['apply_patch', 'local_shell', 'shell', 'code_interpreter'].includes(tool?.type)) {
        const owners = tool.allowed_callers ?? ['direct'];
        if (declared.has(tool.type) || !Array.isArray(owners) || !owners.length || owners.length > 2 ||
            owners.some(t => !['direct', 'programmatic'].includes(t)) ||
            (tool.type === 'local_shell' && owners.includes('programmatic')) ||
            new Set(owners).size !== owners.length) {
          throw new ResponseStreamProtocolError('Invalid client action declaration', id);
        }
        declared.add(tool.type);
        this.actions.set(tool.type, [...owners]);
      }
      if (tool?.type === 'tool_search') {
        this.execution = tool.execution ?? 'server';
        if (this.execution === 'client') this.searchSchema = structuredClone(tool.parameters ?? { type: 'object' });
      }
      if (tool?.type === 'programmatic_tool_calling') this.program = tool.enabled !== false;
      if (!['namespace','shell'].includes(tool?.type) && !directTools.includes(tool?.type)) this.directOnly = false;
    }
  }
  verifyMcp(snapshot, directories, parents, id, partial = false) {
    const [identity, data] = snapshot.payload;
    const [label, name, approval] = identity;
    // Only a saved approval outcome can rely on a sealed private binding.
    const checkActive = this.mcpVisible || (this.boundMcpCatalog && approval == null);
    if (checkActive && !this.loadedMcp.has(label)) throw new ResponseStreamProtocolError('Undeclared MCP server', id);
    let policy = this.mcp.get(label);
    if (snapshot.type === 'mcp_list_tools') {
      for (const [tool, hint] of data[1]) {
        if (policy && !policy.allowed(tool, hint)) {
          throw new ResponseStreamProtocolError('MCP listing conflicts with request', id);
        }
      }
      const declared = this.loadedMcp.has(label) ? policy : null;
      directories.set(label, { policy: declared, names: new Map(data[1].map(([name, hint]) => [name, hint])) });
      return;
    }
    if (!partial) jsonObject(data, id, 'MCP arguments');
    const entry = directories.get(label);
    if (approval == null && entry?.policy && policy?.differs(entry.policy)) {
      // A parallel batch can publish old proposals or program children
      // after its search results. Direct calls had already reserved slots.
      const previous = this.outgoingMcp.get(label);
      // A hidden prior turn cannot erase explicit evidence from this batch.
      if (previous && !previous.differs(entry.policy) &&
          (snapshot.type === 'mcp_approval_request' || (parents.size && previous.programmatic))) {
        policy = previous;
      } else if (this.mcpVisible || entry !== this.priorDirectories.get(label)) {
        throw new ResponseStreamProtocolError('Stale MCP directory after discovery', id);
      }
    }
    if (policy && !policy.allowed(name, null)) throw new ResponseStreamProtocolError('MCP tool conflicts with request', id);
    const complete = checkActive && this.hasInput;
    if (snapshot.type === 'mcp_approval_request' && this.approvals.decisions.has(snapshot.id)) {
      throw new ResponseStreamProtocolError('Repeated MCP approval request', id);
    }
    if (approval != null) {
      if (complete && !this.approvals.decisions.has(approval)) {
        throw new ResponseStreamProtocolError('MCP approval conflicts with request', id);
      }
      return;
    }
    const directory = entry?.names;
    if ((complete || directory) && !directory?.has(name)) {
      throw new ResponseStreamProtocolError('Unlisted MCP tool', id);
    }
    const hint = directory?.get(name);
    const selected = !this.mcpChoices || this.mcpChoices.some(
      ([server, tool]) => server === label && (tool == null || tool === name));
    if (snapshot.type === 'mcp_approval_request' && this.approvalTargets) {
      // The proposal has no caller. Cover every possible caller and use
      // the final history activations when checking the next request.
      const direct = (!parents.size || this.parallel) && (!policy || policy.direct) && selected;
      const program = parents.size > 0 && (!policy || policy.programmatic);
      this.approvalTargets.set(snapshot.id, {original:policy, direct, program, hint, history:this.historyMcp});
    }
    if (policy && !policy.allowed(name, hint)) throw new ResponseStreamProtocolError('MCP hint conflicts with request', id);
    if (!checkActive) {
      // Prior approval results returned above. Hidden history cannot
      // turn an explicitly direct-only target into a program child.
      const visible = this.loadedMcp.has(label) ? policy : null;
      if (!selected || (visible && !visible.direct)) {
        if ((visible && !visible.programmatic) || (this.programHistoryComplete && !parents.size)) {
          throw new ResponseStreamProtocolError('MCP selector conflicts with request', id);
        }
        // Charge at least one program even when its start is hidden.
        this.mcpRequiresProgram = true;
      }
      return;
    }
    // RunMcp may publish a direct proposal after a program starts waiting.
    const directProposal = this.parallel && snapshot.type === 'mcp_approval_request' && policy && !policy.programmatic;
    if (parents.size && !directProposal) {
      // A program can require stricter approval, never waive a visible one.
      if (policy && (!policy.programmatic || (hint != null && policy.requiresApproval(name, hint) &&
          snapshot.type !== 'mcp_approval_request'))) {
        throw new ResponseStreamProtocolError('MCP program call conflicts with request', id);
      }
      return;
    }
    if ((policy && !policy.direct) || !selected) {
      throw new ResponseStreamProtocolError('MCP selector conflicts with request', id);
    }
    if (policy && hint != null) {
      const required = policy.requiresApproval(name, hint);
      // A prior catalog can still impose a stricter grant.
      const fresh = entry !== this.priorDirectories.get(label);
      if ((required || fresh) && required !== (snapshot.type === 'mcp_approval_request')) {
        throw new ResponseStreamProtocolError('MCP approval mode conflicts with request', id);
      }
    }
  }
  permitsAction(type, parent, computer) {
    // requireParent already checked that this invocation is still open.
    if (parent != null && this.priorPrograms.has(parent)) return true;
    const family = computer ?? type.slice(0, -'_call'.length);
    if (parent == null && this.actionChoices && !this.actionChoices.includes(family)) return false;
    const owners = this.actions.get(family);
    if ((computer || parent != null || (this.knownPrefix && (this.registeredContext || family === 'code_interpreter'))) &&
        this.clientCatalogComplete && !owners) return false;
    if (!owners) return !this.closed;
    return owners.includes(parent == null ? 'direct' : 'programmatic');
  }
  verifyContainer(item, id) {
    let owner = this.containers.get(item.type);
    if (item.type === 'code_interpreter_call' && this.registeredContext && this.containers.has(item.type)) {
      if (!applicationId(item.container_id) || !item.container_id.startsWith('cntr_'))
        throw new ResponseStreamProtocolError('Invalid interpreter container',id);
      // Direct auto calls share one binding for this turn. Program
      // children have a separate container lifecycle.
      if (owner == null && !/^ci_p_[0-9a-f]{56}$/.test(item.id)) {
        this.interpreterContainer ??= item.container_id;
        owner = this.interpreterContainer;
      }
    }
    if (owner == null) return;
    if (item.type === 'shell_call') {
      if (item.caller?.type === 'program') return;
      item = item.environment;
    }
    if (item?.container_id !== owner) throw new ResponseStreamProtocolError('Tool container differs from request', id);
  }
  permitsHosted(type, identifier, parents) {
    if (type === 'code_interpreter_call') {
      // Native program Python items carry an invocation ID, no caller.
      // A visible history must have an open program at this position.
      if (/^ci_p_[0-9a-f]{56}$/.test(identifier)) {
        // A sealed program can supply a missing declaration, but the
        // current one, when known, must still permit its Python child.
        const owners = this.actions.get('code_interpreter');
        if (owners && !owners.includes('programmatic')) return false;
        if (!parents.size) return !this.programHistoryComplete;
        return [...parents].some(parent => this.permitsAction(type, parent));
      }
      return this.permitsAction(type, null);
    }
    if (!this.actionChoices) return true;
    if (type === 'web_search_call') return this.actionChoices.some(t => webSearchTypes.includes(t));
    return this.actionChoices.includes(type.slice(0, -'_call'.length));
  }
  activate(rows, schemas) {
    // SameSlot replaces function/custom by name within the same namespace.
    const additions = rows.filter(t => t.type !== 'mcp');
    for (const t of rows) if (t.type === 'mcp') this.loadedMcp.add(t.name);
    const keys = new Set(additions.map(slot));
    this.active = this.active.filter(t => !keys.has(slot(t))).concat(additions);
    for (const key of keys) {
      this.loaded.add(key);
      this.resultSlots.add(key);
      this.schemas.delete(key);
      if (schemas.has(key)) this.schemas.set(key, schemas.get(key));
    }
  }
  history(input, id, submitted, outputs) {
    const searches = new SearchHistory(id, this.closed);
    const direct = new Set(Array.isArray(submitted) ? submitted : []), reserved = [];
    for (const [index, item] of input.entries()) {
      this.approvals.observe(item, id);
      // Apply the invocation-time schema. A later replacement can change
      // new calls only. Do not try to execute historical arguments.
      if (item?.type === 'function_call' && outputs.has(item.call_id)) {
        const key = slot(item);
        const binding = this.resultSlots.has(key) ? this.schemas.get(key) : null;
        if (binding) checkFunctionResult(outputs.get(item.call_id),binding.output,id);
      }
      if (historyResults.includes(item?.type) && !managedPrefix(item)) {
        const result = historicalResult(item, id);
        // Only a retrieved prefix may already have hidden a URL.
        // An invalid original must not match by redaction.
        const invalid = item.type === 'computer_call_output' && !screenshotSource(item.output, !direct.has(item));
        if (item.type === 'local_shell_call_output' && result.call_id == null) {
          const target = this.priorOwners.localTargets.get(result.id);
          if (target != null) Object.assign(result,{call_id:target,legacy:true});
        }
        for (const selector of resultKeys(item,result.call_id)) {
          this.knownResults.set(selector, invalid || this.knownResults.has(selector) ? null : result);
        }
      } else if (!itemReference(item)) {
        const identifier = visibleItemId(item);
        if (nonempty(identifier)) reserved.push([identifier,item.type]);
      }
      if (item?.type === 'mcp_list_tools') {
        if (!shortText(item.server_label, 256)) throw new ResponseStreamProtocolError('Invalid MCP history label', id);
        const policy = this.loadedMcp.has(item.server_label) ? this.mcp.get(item.server_label) : null;
        const names = new Map(mcpDirectory(item, id)[1].map(([n, flag]) => [n, flag]));
        this.priorDirectories.set(item.server_label, { policy, names });
      }
      if (programTypes.includes(item?.type)) {
        const { type, call } = snapshotItem(item, id);
        if (this.endedPrograms.has(call) || (type === 'program' && this.priorPrograms.has(call))) {
          throw new ResponseStreamProtocolError('Repeated program history identity', id);
        }
        if (type === 'program') this.priorPrograms.add(call);
        else {
          if (this.programHistoryComplete && !this.priorPrograms.has(call)) {
            throw new ResponseStreamProtocolError('Orphan program history result', id);
          }
          this.endedPrograms.add(call);
        }
        continue;
      }
      if (opaqueTools(item, index)) {
        // The opaque item may replace a previously known declaration.
        this.loaded.clear();
        this.resultSlots.clear();
        this.knownPrefix = false;
        this.checkAgentSlots = false;
        this.loadedMcp.clear();
        this.historyMcp.clear();
        this.priorDirectories.clear();
        this.execution = null;
      }
      if (!searchTypes.includes(item?.type) && item?.type !== 'additional_tools') continue;
      if (item.type !== 'additional_tools' && !searches.observe(item)) continue;
      const schemas = new Map();
      this.activate(toolRows(item.tools, id, { schemas }), schemas);
      this.options(item.tools, id, true);
    }
    // Reserve IDs of messages, proposals and calls, except for a
    // legacy local result that names its own call by the original alias.
    for (const [identifier,type] of reserved) {
      const selector = 'id:'+identifier;
      if (type !== 'local_shell_call' || !this.knownResults.get(selector)?.legacy) this.knownResults.set(selector,null);
    }
    searches.finish();
  }
  search(row, id, allowStart = false, native = false) {
    const { type, execution, status, payload } = row;
    if (this.blocked || ((this.clientCatalogComplete || this.execution) && this.execution !== execution)) {
      throw new ResponseStreamProtocolError('Unexpected tool search execution', id);
    }
    if (type === 'tool_search_call') {
      // The writer publishes this marker before collecting arguments.
      if (allowStart && status === 'in_progress' && keys(payload, [])) return;
      if (status === 'incomplete' && keys(payload, [])) return;
      if (status !== 'completed' && status !== 'incomplete') {
        throw new ResponseStreamProtocolError('Invalid completed search call', id);
      }
      if (this.execution === 'client') {
        const value = receiptJson(JSON.stringify(payload), id, 'tool search arguments', () => true);
        checkSchemaValue(value, this.searchSchema, id, 'Search arguments differ from declaration');
      }
      if (execution === 'server') {
        const { paths } = payload;
        // The schema counts characters. Only execution also checks the byte limit.
        const limit = status === 'completed' ? 256 : 4 * 256;
        if (Object.keys(payload).length !== 1 || !Array.isArray(paths) || !paths.length || paths.length > 16 ||
            paths.some(p => !shortText(p, limit) || [...p].length > 256)) {
          throw new ResponseStreamProtocolError('Invalid server search paths', id);
        }
        if (status === 'completed') this.pending.push(paths);
      }
      return;
    }
    if (execution !== 'server' || status !== 'completed' || !this.pending.length) {
      throw new ResponseStreamProtocolError('Unpaired tool search output', id);
    }
    const paths = this.pending.shift();
    this.agentDiscovery = this.appendAgentTools;
    // An unavailable parent catalog cannot license a reserved name.
    for (const [row] of payload) {
      if (!this.reservedAgentFunction(row)) continue;
      if (row.type === 'function')
        throw new ResponseStreamProtocolError('Conflict with hosted agent tool name',id);
      // Custom names only collide if the continuation appends hosted tools.
      this.discoveredAgentCustom = true;
    }
    if (this.clientCatalogComplete || this.deferred.length || this.execution) {
      const expected = this.deferred.filter(([t]) => paths.includes(t.namespace ?? t.name) ||
        (t.namespace && paths.includes(t.namespace + '.' + t.name)));
      if (payload.length !== expected.length) {
        throw new ResponseStreamProtocolError('Discovery differs from deferred declarations', id);
      }
      const schemas = this.originalSchemas;
      for (const [index, [row, pin, target]] of payload.entries()) {
        const [wanted, allowed, bound] = expected[index];
        // Slim public projections can omit the private endpoint.
        if (!isDeepStrictEqual(row, wanted) || !matchesProjection(pin, allowed, native) ||
            (bound != null && (native || target != null) && target !== bound)) {
          throw new ResponseStreamProtocolError('Discovery differs from deferred declarations', id);
        }
      }
      for (const [t] of expected) {
        // A program from the same parallel batch still uses the pre-search
        // tools. Its position alone cannot prove the new schema was in force.
        if (this.ambiguousOutputs && this.parallel && t.type === 'function' && t.child) {
          const key = slot(t);
          if (!this.resultSlots.has(key)) {
            if (!this.knownPrefix) this.ambiguousOutputs.add(key);
          } else if (this.active.some(r => r.type === t.type && r.child && r.async === t.async && slot(r) === key) &&
              (!sameDeclaration(this.schemas.get(key).output ?? null, schemas.get(key).output ?? null) ||
               !sameDeclaration(this.schemas.get(key).schema ?? null, schemas.get(key).schema ?? null))) {
            this.ambiguousOutputs.add(key);
          }
        }
        if (t.type !== 'mcp') continue;
        const initial = this.initialMcp.get(t.name);
        if (this.parallel && this.loadedMcp.has(t.name) && initial.differs(this.mcp.get(t.name))) {
          this.outgoingMcp.set(t.name, this.mcp.get(t.name));
        }
        this.mcp.set(t.name, initial);
        this.historyMcp.set(t.name, initial);
      }
      this.activate(expected.map(([row]) => row), schemas);
    }
  }
  reservedAgentFunction({type,name,namespace,direct}) {
    const named = type === 'function' || (type === 'custom' && this.appendAgentTools);
    return this.reserveAgentNames && named && namespace == null && direct &&
      (agentToolNames.has(name) || (this.managedAgent && agentLifecycle.has(name)));
  }
  checkAgentNames(id) {
    if (this.reserveAgentNames && this.active.some(row => this.reservedAgentFunction(row)))
      throw new ResponseStreamProtocolError('Conflict with hosted agent tool name',id);
    this.checkAgentCapacity(id);
  }
  checkAgentContinuation(id, exhausted) {
    if (!this.agentDiscovery) return;
    this.agentDiscovery = false;
    if (!exhausted && this.discoveredAgentCustom)
      throw new ResponseStreamProtocolError('Conflict with hosted agent tool name',id);
    this.checkAgentCapacity(id, exhausted);
  }
  checkAgentCapacity(id, exhausted = false) {
    // The service counts private MCP expansions. Enforce the locally known minimum.
    if (!this.appendAgentTools || !this.checkAgentSlots) return;
    // Normalization still bounds active tools before native removal.
    let count = exhausted ? 0 : agentToolNames.size + (this.managedAgent ? agentLifecycle.size : 0);
    for (const row of this.active) if (['function','custom'].includes(row.type) && row.direct) ++count;
    for (const owners of this.actions.values()) if (owners.includes('direct')) ++count;
    count += this.fileLimits.length + this.webLimits.length + Number(Boolean(this.program)) +
      Number(Boolean(this.execution));
    if (count > 128)
      throw new ResponseStreamProtocolError('Hosted agent tools exceed callable capacity',id);
  }
  programOutputs() {
    // Bind program children to the declarations visible when the program began.
    const entries = new Map();
    const counts = new Map();
    for (const row of this.active) {
      if (['function','custom'].includes(row.type)) counts.set(slot(row), (counts.get(slot(row)) ?? 0) + 1);
    }
    for (const row of this.active) {
      const key = slot(row);
      if (['function','custom'].includes(row.type) && row.child && this.resultSlots.has(key) &&
          counts.get(key) === 1 && !this.ambiguousOutputs.has(key)) {
        entries.set(key, { row, binding: row.type === 'function' ? this.schemas.get(key) : null });
      }
    }
    return entries;
  }
  strictPeer() {
    // Only locally bound direct declarations in the currently active catalog.
    return this.active.some(row => row.direct && this.resultSlots.has(slot(row)) &&
      (row.type === 'custom' || (row.type === 'function' && this.schemas.get(slot(row)).strict)));
  }
  arguments(identity, data, id) {
    const [kind, , , name, namespace, , owner, parent] = identity;
    if (owner === 'program' && this.priorPrograms.has(parent) && this.dispatches) {
      const binding = programDeclaration(this.dispatches, identity, id);
      if (binding) {
        const value = jsonObject(data, id, 'function arguments');
        checkSchemaValue(value, binding.schema, id, 'Function arguments differ from declaration');
      }
      return;
    }
    if (kind !== 'function_call') return;
    const value = jsonObject(data, id, 'function arguments');
    // A prior program retains its own sealed declarations.
    if (owner === 'program' && this.priorPrograms.has(parent)) return;
    const key = slot({ name, namespace });
    const binding = this.schemas.get(key);
    // CallsContract also checks explicitly advisory program tools.
    if ((!this.clientCatalogComplete && !this.loaded.has(key)) || !binding) return;
    if (owner !== 'program' && binding.advisory) {
      if (!this.resultSlots.has(key)) return;
      if (!this.constrained && !this.strictPeer()) {
        const adapter = Boolean(this.execution || this.program || this.searchSlots.size);
        if (adapter || this.forceFirst) return { value, schema: binding.schema, adapter };
        return;
      }
    }
    checkSchemaValue(value, binding.schema, id, 'Function arguments differ from declaration');
  }
}

function checkDiscoveryNames(tools, id) {
  // A single historical catalog cannot override itself, even in progress.
  const slots = new Set(), namespaces = new Set(), labels = new Set();
  let search = false;
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid or duplicate search declaration',id); };
  const rows = toolRows(tools,id);
  for (const row of rows) {
    if (row.type === 'mcp') {
      if (!shortText(row.name,256) || labels.has(row.name)) invalid();
      labels.add(row.name);
    } else {
      const key = slot(row);
      if (!toolName(row.name) || slots.has(key)) invalid();
      slots.add(key);
    }
  }
  for (const tool of tools) {
    if (tool?.type === 'tool_search') {
      if (search || (Object.hasOwn(tool,'execution') && !['client','server'].includes(tool.execution))) invalid();
      search = true;
    }
    if (tool?.type === 'namespace') {
      if (!toolName(tool.name) || namespaces.has(tool.name)) invalid();
      namespaces.add(tool.name);
    }
  }
  return rows;
}

function registeredClients(tools, id, initial, history = []) {
  const named = tools.filter(t => ['namespace','function','custom'].includes(t?.type));
  const rows = checkDiscoveryNames(named,id);
  // Discovery validates all parameters, including advisory declarations.
  let discovery = !initial || rows.some(t => t.deferred) || history.some(searchHistoryRow);
  for (const tool of tools) {
    if (tool?.type === 'tool_search') {
      discovery = true;
      // Only search parameters permit a boolean root.
      if (tool.parameters != null && typeof tool.parameters !== 'boolean') declarationSchema(tool.parameters,id,true);
    } else if (tool?.defer_loading === true) discovery = true;
  }
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid registered client declaration',id); };
  if (rows.length > 128) invalid();
  for (const group of named) {
    let children = [group];
    if (group.type === 'namespace') {
      if (Object.keys(group).some(k => !['type','name','description','tools'].includes(k)) ||
          typeof group.description !== 'string') invalid();
      children = group.tools;
    }
    for (const child of children) {
      // Top-level custom declarations allow nulls omitted in the stored item schema.
      // Project absent function fields without changing the original or cursor.
      let shape = child.type === 'function' ? {parameters:null,strict:null,...child} : child;
      if (initial && child.type === 'custom') {
        shape = {...child};
        for (const k of ['description','format']) if (shape[k] === null) delete shape[k];
      }
      if (!writeReference({type:'additional_tools',id:'shape_only',role:'developer',tools:[shape]},[])) invalid();
      if (child.type === 'function') {
        const params = child.parameters;
        if (params != null) {
          if (!object(params) || (Object.hasOwn(params,'properties') && !object(params.properties))) invalid();
          if (child.strict === true || discovery) declarationSchema(params,id,child.strict !== true);
          if (child.strict == null) argumentBinding(child,id);
        }
        if (child.output_schema != null) declarationSchema(child.output_schema,id,true);
      }
    }
  }
  // SameSlot uses the public name inside the namespace across both families.
  return new Map(rows.filter(row => !initial || !row.deferred).map(row => [slot(row),row]));
}

function clientMatches(options, name) {
  // ToolSelection tries global, then qualified, then bare names.
  let matches = options.filter(row => row.namespace == null && row.name === name);
  if (!matches.length) matches = options.filter(row => row.namespace && row.namespace + '.' + row.name === name);
  if (!matches.length) matches = options.filter(row => row.name === name);
  return matches;
}

function registeredSelectors(choice, id) {
  // The public grammar applies to both registration and live overrides.
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid tool choice selector',id); };
  if (typeof choice === 'string') {
    if (!['none','auto','required'].includes(choice)) invalid();
    return [];
  }
  let selectors = [choice];
  if (choice?.type === 'allowed_tools') {
    selectors = choice.tools;
    if (!keys(choice,['type','mode','tools']) || !['auto','required'].includes(choice.mode) ||
        !Array.isArray(selectors) || !selectors.length || selectors.length > 128) invalid();
  }
  const kinds = ['function','custom','mcp','file_search',...webSearchTypes,...directSelections];
  for (const item of selectors) if (!kinds.includes(item?.type)) invalid();
  return selectors;
}

function registeredClientSelection(selectors, clients, id, {registration = false, known = true} = {}) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid client tool choice selector',id); };
  const selected = new Set();
  for (const selector of selectors) {
    if (!['function','custom'].includes(selector?.type)) continue;
    const {name,type} = selector;
    if (!toolName(name) || !keys(selector,['type','name'])) invalid();
    if (!known) continue;
    const options = [...clients.values()].filter(row => row.type === type);
    // ToolSelection picks the name before checking caller permissions.
    const matches = clientMatches(options,name);
    if (!matches.length) {
      // Registration normalizes choices before the live request can add definitions.
      if (!registration || /^(q4t_ns_|q4t_builtin_)/.test(name)) invalid();
      continue;
    }
    if (matches.length !== 1 || !matches[0].direct || (!registration && selected.has(slot(matches[0])))) invalid();
    selected.add(slot(matches[0]));
  }
}

function checkCatalogCapacity(tools, rows, id) {
  // Mirror PlanResponsesToolCatalog and ResolveResponsesToolHistory.
  const invalid = () => { throw new ResponseStreamProtocolError('Registered tool catalog exceeds capacity',id); };
  const slots = new Map(), headers = new Map();
  let loaded = 0, activations = 0;
  function width(value) {
    try {
      return Buffer.byteLength(JSON.stringify(value));
    } catch { invalid(); }
  }
  function publicWidth(tool) {
    if (!object(tool)) invalid();
    if (tool.type === 'function') {
      const {schema,strict} = argumentBinding(tool,id);
      return width({...tool,parameters:schema,strict});
    }
    return width(tool);
  }
  function add(group, initial, complete = true) {
    if (!Array.isArray(group) || group.length > 128) invalid();
    // CaptureMcpCredentials precedes invocation planning. The original
    // registration still has its own byte limit before projection.
    group = group.map(tool => {
      if (tool?.type !== 'mcp') return tool;
      const {headers,authorization,...visible} = tool;
      return visible;
    });
    if (width(group) > 2 * 1024 * 1024) invalid();
    let declared = 0, payload = group.length ? 1 : 2;
    for (const tool of group) {
      const namespace = tool?.type === 'namespace';
      const space = namespace ? tool.name : null;
      const children = namespace ? tool.tools : [tool];
      if (!Array.isArray(children) || (namespace && typeof space !== 'string')) invalid();
      // The empty namespace header includes brackets. The outer element
      // separator pays for the first child of its nested array.
      const header = namespace ? width({...tool,tools:[]}) : 0;
      payload += header;
      for (const child of children) {
        const kind = child?.type;
        // Search is separate during declaration expansion but still active.
        if ((namespace || kind !== 'tool_search') && ++declared > 128) invalid();
        if (!complete) continue;
        // The implicit search execution applies only to the initial slot.
        const planned = initial && kind === 'tool_search' ? {execution:'server',...child} : child;
        const amount = 1 + publicWidth(planned);
        payload += amount;
        if (initial && child?.defer_loading === true) continue;
        const slot = ['function','custom'].includes(kind) ? ['named',space,child.name] :
          kind === 'mcp' ? ['mcp',child.server_label] : [kind];
        if (slot.some(k => k != null && typeof k !== 'string')) invalid();
        if (namespace) headers.set(space,header);
        // Updates replace only the first matching initial slot.
        const key = JSON.stringify(slot);
        slots.set(initial && slots.has(key) ? slots.size : key,amount);
        if (slots.size > 128) invalid();
      }
    }
    if (complete && !initial) {
      loaded += payload;
      let total = 1;
      for (const size of headers.values()) total += size;
      for (const size of slots.values()) total += size;
      if (++activations > 128 || loaded > 8 * 1024 * 1024 || total > 2 * 1024 * 1024) invalid();
    }
  }
  add(tools ?? [], true);
  for (const row of rows) {
    if (row?.type === 'additional_tools' || row?.type === 'tool_search_output') {
      add(row.tools,false,row.type === 'additional_tools' || (row.status ?? 'completed') === 'completed');
    }
  }
}

function searchShape(row) {
  if (!['additional_tools','tool_search_output'].includes(row?.type) || !Array.isArray(row.tools)) return row;
  // The item union checks only the JSON type of these numbers. Check
  // limits, policy and exact page equality with the unmodified tokens.
  function shape(value) {
    if (JSON.isRawJSON?.(value)) return 0;
    if (Array.isArray(value)) return value.map(shape);
    if (object(value)) return Object.fromEntries(Object.entries(value).map(([k,v]) => [k,shape(v)]));
    return value;
  }
  return {...row,tools:row.tools.map(t => t?.type === 'file_search' ? shape(t) : t)};
}

function checkPromptSearches(rows, id, posted) {
  // Registration sees literals. Invocation sees the resolved timeline.
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid registered tool search history', id); };
  const searches = new SearchHistory(id,true);
  const offset = posted ? rows.length - posted.length : 0;
  const owners = new Set(), others = new Set();
  for (const [index,row] of rows.entries()) {
    const key = mcpHasResult(row) ? row.id : row?.call_id;
    if (row?.type === 'tool_search_output' || row?.type === 'additional_tools') checkDiscoveryNames(row.tools,id);
    if (row?.type === 'additional_tools' && row.role !== 'developer') invalid();
    if (!searchTypes.includes(row?.type) && row?.type !== 'additional_tools') {
      if (typeof key === 'string') others.add(key);
      continue;
    }
    // Only a literal input gets defaults. Stored originals are public rows.
    const local = !!posted && (index < offset || itemReference(posted[index-offset]));
    // Inherited client histories predate explicit execution. References
    // still require the complete saved original.
    const original = index < offset && !Object.hasOwn(row,'execution') && shortText(key,256) ?
      {...row,execution:'client'} : row;
    const view = local ? {...original} : row.type === 'additional_tools' ? {...row,id:row.id ?? 'shape_only'} :
      {execution:'client',call_id:null,...row,id:row.id ?? 'shape_only',status:row.status ?? 'completed'};
    const includes = new Set();
    if (Object.hasOwn(view,'created_by') || !applicationId(view.id) || !storedToolJson(row,local) ||
        !writeProjection(view,includes) || !writeReference(local ? searchShape(view) : view,includes) ||
        (local && !isDeepStrictEqual(view,original))) invalid();
    if (row.type === 'additional_tools') continue;
    searches.observe(view);
    if (row.type === 'tool_search_call' && view.status === 'completed' && view.execution === 'client')
      owners.add(key);
  }
  searches.finish();
  for (const key of owners) if (others.has(key)) invalid();
}

const registeredCalls = [...callTypes,'function_call_output','custom_tool_call_output'];
const registeredAutomatic = [...hostedSearch,'code_interpreter_call'];
const registeredActionCalls = [...actionTypes,'shell_call'];
const registeredActions = [...registeredActionCalls,...registeredActionCalls.map(k => k+'_output')];
const registeredMcpTypes = [...mcpTypes,'mcp_approval_response'];
const registeredHistory = ['reasoning','compaction',...registeredAutomatic,...registeredActions,...registeredMcpTypes,...programTypes];

// Internal to the reader and follow-up projection. These rows are never
// rendered as message variables, even when their text contains braces.
export function registeredLiteral(kind) {
  return searchTypes.includes(kind) || registeredCalls.includes(kind) || registeredHistory.includes(kind) ||
    registeredAgent.includes(kind);
}

const registeredAgent = ['multi_agent_call','multi_agent_call_output'];
const agentHistoryRow = row => registeredAgent.includes(row?.type) ||
  (row?.type === 'message' && Object.hasOwn(row,'agent'));

const searchHistoryRow = row => searchTypes.includes(row?.type) || row?.type === 'additional_tools';

function historyHas(predicate, rows, request, history) {
  return [rows,request?.input,history?.referenced_items,history?.inherited?.items,history?.sealed_prefix?.items]
    .some(group => Array.isArray(group) && group.some(predicate));
}

function registeredHostedSelection(selectors, files, web, actions, known, id) {
  let expanded = selectors.length;
  for (const selector of selectors) {
    const kind = selector?.type;
    if (!registeredSearchType(kind) && !directSelections.includes(kind)) continue;
    let count = directSelections.includes(kind) ? Number(!!actions[kind]) : files;
    if (web.has(kind)) {
      const preview = kind.startsWith('web_search_preview');
      count = 0;
      for (const [key,n] of web) {
        if (key.startsWith('web_search_preview') === preview) count += n;
      }
    }
    expanded += count - 1;
    if (!keys(selector,['type']) || (known && (!count || expanded > 128))) {
      throw new ResponseStreamProtocolError('Invalid hosted selection',id);
    }
  }
}

// Validate live overrides without treating a private MCP request as public.
function effectiveHostedTools(request, defaults, history, rows, posted, id) {
  const initial = (request.tools === undefined ? defaults?.tools : request.tools) ?? [];
  if (!Array.isArray(initial)) throw new ResponseStreamProtocolError('Invalid registered tools',id);
  const actions = registeredDirectSlots(initial,id,request.tools === undefined);
  const clients = registeredClients(initial,id,true,rows);
  let files = 0;
  const web = new Map(webSearchTypes.map(k => [k,0]));
  for (const tool of initial) {
    if (tool?.type === 'file_search') {
      registeredFileSearch(tool,id,true);
      files++;
    } else if (web.has(tool?.type)) {
      registeredWebSearch(tool,id,true);
      web.set(tool.type,web.get(tool.type)+1);
    }
  }
  const offset = rows.length - posted.length;
  for (const [i,row] of rows.entries()) {
    if (row?.type !== 'tool_search_output' && row?.type !== 'additional_tools') continue;
    const local = i < offset || itemReference(posted[i - offset]);
    const active = row.type === 'additional_tools' || (row.status ?? 'completed') === 'completed';
    const slot = registeredDirectSlots(row.tools,id,local);
    const additions = registeredClients(row.tools,id,false);
    if (active) {
      checkDirectSlots(Object.assign(actions,slot),id);
      for (const [key,t] of additions) clients.set(key,t);
    }
    for (const tool of row.tools) {
      if (tool?.type === 'file_search') {
        registeredFileSearch(tool,id,false,local);
        if (active) files ||= 1;
      } else if (web.has(tool?.type)) {
        registeredWebSearch(tool,id,false);
        if (active) web.set(tool.type,web.get(tool.type) || 1);
      }
    }
  }
  const known = (request.tools !== undefined || defaults?.tools !== undefined) &&
    request.agent == null && request.session == null &&
    ((request.conversation == null && request.previous_response_id == null) || history?.inherited != null) &&
    !rows.some(opaqueTools) &&
    (history?.sealed_prefix != null || !rows.some(t => t?.type === 'reasoning' && t.encrypted_content));
  const choice = request.tool_choice === undefined ? defaults?.tool_choice : request.tool_choice;
  const selectors = registeredSelectors(choice === undefined ? 'auto' : choice,id);
  registeredHostedSelection(selectors,files,web,actions,known,id);
  registeredClientSelection(selectors,clients,id,{known});
}

function registeredTail(sources, request, history, id, multiAgent, materialize, discovery, defaults) {
  // Resolve the combined history privately. The tool-only follow-up must
  // settle its own template without borrowing submitted tool results.
  const named = historyHas(agentHistoryRow,sources,request,history);
  if (discovery) checkPromptSearches(sources,id);
  const invalid = () => { throw new ResponseStreamProtocolError(
    named ? 'Invalid registered agent history' : 'Invalid registered tool search history',id); };
  let suffix = materialize ? [] : (request.input ?? []);
  if (typeof suffix === 'string') suffix = [{role:'user',content:suffix}];
  if ((named && multiAgent === false) || !Array.isArray(suffix) || sources.length + suffix.length > 4096) invalid();
  const posted = [...sources,...suffix];
  const timeline = toolInputs({...request,input:posted},history,id);
  if (discovery) {
    checkPromptSearches(timeline,id,posted);
    checkCatalogCapacity(request.tools === undefined ? defaults?.tools : request.tools,timeline,id);
  }
  // Opaque references and seals can also occur without visible discovery rows.
  effectiveHostedTools(request,defaults,history,timeline,posted,id);
  // toolInputs checked every ID in a resolved history.
  if (history == null) messageIds(timeline,id);
  if (!discovery && !named) return [];
  const offset = timeline.length - posted.length;
  const agents = new Map(), other = new Set(), ids = new Set();
  for (const [index,row] of timeline.entries()) {
    const kind = row?.type, key = row?.call_id;
    if (!object(row) || itemReference(row)) invalid();
    if (row.id != null) {
      if (!applicationId(row.id) || ids.has(row.id)) invalid();
      ids.add(row.id);
    }
    if (!agentHistoryRow(row)) {
      const identity = mcpHasResult(row) ? row.id : key;
      if (typeof identity === 'string') {
        if (agents.has(identity)) invalid();
        other.add(identity);
      }
      continue;
    }
    const reference = index >= offset && itemReference(posted[index - offset]);
    // toolInputs checked owner, content and original scores. The batch
    // check below still binds the child to its wait.
    if (kind === 'message' && (reference || index < offset)) continue;
    if (!storedToolJson(row,reference || index < offset)) invalid();
    const view = kind !== 'message' && row.id == null && !reference && index >= offset ?
      {...row,id:'shape_only'} : row;
    if (!conversationShape(view,compactAgentShapes[kind])) invalid();
    if (reference) {
      // Saved output identities and their public projections remain strict.
      agentOwner(row,id);
      const visible = {...row};
      if (!writeProjection(visible,new Set()) || !isDeepStrictEqual(visible,row)) invalid();
    }
    if (kind === 'message') {
      if (!row.content.length) invalid();
      continue;
    }
    if (!shortText(key,256) || other.has(key)) invalid();
    if (kind === 'multi_agent_call') {
      jsonObject(row.arguments,id,'agent arguments');
      if (agents.has(key)) invalid();
      agents.set(key,row.action);
    } else {
      if (agents.get(key) !== row.action) invalid();
      agents.set(key,null); // Keep spent IDs reserved.
    }
  }
  for (const action of agents.values()) if (action !== null) invalid();
  // Infer on private rows before observing the batch. The parent page
  // still has to agree with the original submission.
  const start = offset + sources.length, tail = timeline.slice(start);
  const last = tail.findLastIndex(row => row.type === 'function_call_output' && row.call_id == null);
  if (last >= 0) {
    const requestCopy = {...request}, slots = new Map();
    delete requestCopy.prompt;
    const actions = pendingFunctions(timeline.slice(0,start+last+1),requestCopy,history,id,slots,offset);
    if (!writeInferredTargets(actions,slots,new Map(),true)) invalid();
    for (const [position,index] of slots) if (index >= start)
      tail[index-start] = {...timeline[index],call_id:actions[position].call_id};
  }
  return tail;
}

function registeredPrograms(rows, prior, sources, id) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid registered program history',id); };
  const programs = new Set(), references = new Set();
  let children = false;
  for (const item of prior) {
    if (item?.type === 'program') programs.add(item.call_id);
    else if (item?.type === 'program_output') programs.delete(item.call_id);
  }
  for (const [index,row] of rows.entries()) {
    const kind = row?.type, key = row?.call_id;
    const reference = itemReference(sources[index]) || projectedResult(sources[index]);
    if (programTypes.includes(kind)) {
      snapshotItem(row,id);
      if (kind === 'program') {
        if (programs.has(key)) invalid();
        programs.add(key);
      } else if (!programs.delete(key)) invalid();
      children = true;
    } else if (row?.caller?.type === 'program') {
      const caller = row.caller;
      if (!object(caller) || Object.keys(caller).length !== 2 || !shortText(caller.caller_id,256) ||
          !programs.has(caller.caller_id) || (!shortText(key,256) && !(key == null && kind === 'function_call_output')) ||
          ![...registeredCalls,'shell_call','shell_call_output','apply_patch_call','apply_patch_call_output'].includes(kind))
        invalid();
      if (kind === 'function_call') jsonObject(row.arguments,id,'program child arguments');
      if ([...callTypes,'shell_call','apply_patch_call'].includes(kind)) {
        if (reference) references.add(key);
      } else if (references.has(key) && !reference) invalid();
      children = true;
    }
  }
  return children;
}

function registeredAction(row, id, reference, pending, seen, aliases) {
  // A historical pair is evidence only. It cannot authorize a new action.
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid registered client action history',id); };
  if (!object(row) || !storedToolJson(row,reference) || Object.hasOwn(row,'created_by') ||
      (row.caller != null && row.caller.type !== 'program' && !isDeepStrictEqual(row.caller,{type:'direct'}))) invalid();
  const kind = row.type;
  if (!reference && !conversationShape(row,actionInputShapes[kind])) invalid();
  if (['computer_call','local_shell_call','local_shell_call_output'].includes(kind) && !applicationId(row.id)) invalid();
  // Check the canonical stored shape without rewriting the submitted record.
  const view = {...row,id:row.id ?? 'shape_only'};
  if (['computer_call_output','shell_call','shell_call_output'].includes(kind)) view.status ??= 'completed';
  if (kind === 'shell_call') {
    if (!object(row.action)) invalid();
    view.environment ??= null;
    view.action = {timeout_ms:null,max_output_length:null,...row.action};
  } else if (kind === 'shell_call_output') {
    view.max_output_length ??= null;
  } else if (kind === 'computer_call_output' && view.acknowledged_safety_checks == null) {
    delete view.acknowledged_safety_checks;
  } else if (kind === 'local_shell_call_output' && !Object.hasOwn(row,'call_id')) {
    view.call_id = aliases.get(row.id);
  }
  const allowed = {shell_call:['completed','incomplete'],shell_call_output:['completed','incomplete'],
    apply_patch_call_output:['completed','failed'],local_shell_call_output:[undefined,null,'completed']};
  const key = view.call_id;
  if (!shortText(key,256) || !(allowed[kind] ?? ['completed']).includes(view.status) || !responseReference(view)) invalid();
  if (registeredActionCalls.includes(kind)) {
    if (seen.has(key)) invalid();
    if (kind === 'computer_call') computerSnapshot(view,id,null);
    if (kind === 'local_shell_call') {
      if (aliases.has(key) || aliases.has(row.id)) invalid();
      aliases.set(row.id,key).set(key,key);
    }
    seen.add(key);
    pending.set(key,row);
  } else {
    const target = pending.get(key);
    if (!target || target.type+'_output' !== kind) invalid();
    if (kind === 'local_shell_call_output' && (aliases.get(key) !== key ||
        (aliases.has(row.id) && aliases.get(row.id) !== key))) invalid();
    if (kind === 'computer_call_output' && (!screenshotSource(view.output,reference) ||
        !computerConfirmed(view,computerChecks(target.pending_safety_checks)))) invalid();
    pending.delete(key);
  }
  return view;
}

function registeredMcp(rows, prior, request, id, followup) {
  // Compare retained MCP records without promoting historical decisions.
  if (!rows.some(row => registeredMcpTypes.includes(row?.type))) return rows;
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid registered MCP history',id); };
  const records = new McpApprovals([],undefined,id), targets = new Set();
  for (const item of prior) if (registeredMcpTypes.includes(item?.type)) records.observe(item,id);
  // The service authenticates the seal. Check its public identity here.
  let sealed = Array.isArray(request.input) && request.input.some(t => t?.type === 'compaction' && compactionId(t));
  for (let i = rows.length - 1; i >= 0; --i) {
    const row = rows[i], kind = row?.type;
    if (kind === 'compaction') sealed = true;
    if (!registeredMcpTypes.includes(kind)) continue;
    if (!object(row) || !storedToolJson(row,true)) invalid();
    let key = row.approval_request_id, view = row;
    if (kind === 'mcp_approval_response') {
      // An extra live decision in a template is not a reviewed submission.
      if (followup && !sealed) invalid();
      view = {request_id:key,...row,id:row.id ?? 'shape_only'};
      if (!shortText(key,1024)) invalid();
    } else {
      hostedIdentity(row,id);
      if (kind === 'mcp_list_tools') {
        mcpDirectory(row,id);
      } else {
        const status = row.status;
        if (!['incomplete','in_progress'].includes(status)) jsonObject(row.arguments,id,'MCP arguments');
        if (kind === 'mcp_approval_request') {
          key = row.id;
        } else {
          if (key != null && !shortText(key,1024)) invalid();
          if (typeof row.error === 'string') invalid();
          mcpReceipt(view,id,undefined,false,true);
        }
      }
    }
    if (!applicationId(view.id) || !responseReference(view)) invalid();
    if (key != null) targets.add(key);
    records.observe(view,id);
  }
  records.checkLocal(id,targets);
  return rows;
}

function registeredHistoryItem(row, id) {
  // Preserve literal input. Only the service can authenticate an opaque prefix.
  const invalid = new ResponseStreamProtocolError('Invalid registered history item', id);
  if (!object(row) || Object.hasOwn(row,'created_by') || !storedToolJson(row)) throw invalid;
  if (row.type === 'compaction') {
    const identity = compactionId(row);
    if (identity === null) throw invalid;
    // CanonicalItem takes an omitted ID from the compaction envelope.
    row = {...row,id:identity};
  }
  if (!applicationId(row.id) || !responseReference(row)) throw invalid;
  return row;
}

function registeredRows(rows, request, history, id, exact) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid registered item reference', id); };
  const refs = rows.filter(t => itemReference(t) || projectedResult(t));
  if (!refs.length && !exact && rows[0]?.type !== 'compaction') return rows;
  if (refs.some(t => !object(t) || !applicationId(t.id))) invalid();
  let originals = history?.referenced_items ?? [];
  if (!Array.isArray(originals) || originals.length > 4096) invalid();
  if (!exact) {
    // Parent and single readers share the list with ordinary input.
    const keys = new Set(refs.map(t => t.id));
    originals = originals.filter(t => keys.has(t?.id));
  }
  // The complete input still consumes every original exactly once.
  const leading = rows.length && itemReference(rows[0]) ? originals.find(t => t?.id === rows[0].id) : rows[0];
  const local = {referenced_items:originals};
  if (leading?.type === 'compaction' && history) {
    // Validate against the saved prefix without replaying it twice.
    for (const key of ['inherited','sealed_prefix']) if (Object.hasOwn(history,key)) local[key] = history[key];
  }
  const complete = toolInputs({...request,input:rows},local,id);
  const resolved = complete.slice(complete.length - rows.length);
  const includes = new Set();
  for (const [i, source] of rows.entries()) {
    // Legacy local shell result IDs can also name an invocation directly.
    if (source?.type === 'function_call_output' && projectedResult(source) && projectedResult(resolved[i])) invalid();
    if (!itemReference(source)) continue;
    const item = resolved[i], kind = item?.type;
    // toolInputs checked the original. A projected page can mask URLs and scores.
    if (kind === 'message') continue;
    if (!object(item) || !storedToolJson(item,['additional_tools','tool_search_output'].includes(kind)) ||
        Object.hasOwn(item,'created_by') ||
        (kind !== 'additional_tools' && !registeredLiteral(kind))) invalid();
    if (kind === 'additional_tools' && item.role !== 'developer') invalid();
    if (registeredCalls.includes(kind) && item.status !== 'completed') invalid();
    const view = {...mcpPageItem(item,id)};
    // Input-list copies have status, the conversation shape does not.
    if (kind.startsWith('custom_')) delete view.status;
    const visible = {...view};
    if ((!agentHistoryRow(view) && !responseReference(searchShape(view))) || !writeProjection(visible,includes) ||
        !isDeepStrictEqual(visible,view)) invalid();
    resolved[i] = view;
  }
  return resolved;
}

// Internal shared projection for the single reader and the follow-up page
// reader. The pinned definition and the original write are never modified.
export function resolveRegisteredCalls(sources, request, history, id, {materialize=false, outputs, checkTools, multiAgent, defaults}={}) {
  let rows = registeredRows(sources,request,history,id,materialize);
  const discovery = historyHas(searchHistoryRow,sources,request,history);
  const tail = registeredTail(sources,request,history,id,multiAgent,materialize,discovery,defaults);
  if (!rows.length && !tail.length && !discovery && !historyHas(agentHistoryRow,[],null,history)) return rows;
  const invalid = () => { throw new ResponseStreamProtocolError('Unverified registered client call history', id); };
  const inherited = history?.inherited?.items ?? [], prefix = history?.sealed_prefix?.items ?? [];
  if (!Array.isArray(inherited) || !Array.isArray(prefix) || prefix.length + inherited.length + rows.length > 4096)
    invalid();
  const prior = [...prefix,...inherited];
  rows = registeredMcp(rows,prior,request,id,materialize);
  const programRows = registeredPrograms(rows,prior,sources,id) ? rows.slice() : null;
  const seen = new Set(prior.map(row => row?.call_id));
  const ids = new Set(prior.map(row => row?.id));
  // One pending batch spans all three segments. Only the registered rows
  // are projected, so submitted inputs stay in their own slots.
  const waiting = new Set(), agentWaits = new Map();
  // Keep spent IDs reserved even after the first sibling result.
  const siblings = new Map();
  let returning = false, steering = false, searches = 0, automatic = false;
  function observe(row, inherited = false) {
    const kind = row?.type;
    const key = row?.call_id ?? (kind === 'local_shell_call_output' ? aliases.get(row.id) : undefined);
    const active = !!(waiting.size || searches), child = row?.caller?.type === 'program';
    const call = !child && (callTypes.includes(kind) || registeredActionCalls.includes(kind));
    if (consumeWaitChild(agentWaits,waiting,row)) return;
    if (active && kind === 'message' && agentHistoryRow(row)) invalid();
    const terminal = mcpHasResult(row);
    if (terminal) {
      if (!applicationId(row.id) || seen.has(row.id)) invalid();
      seen.add(row.id);
    }
    if (discovery && child && siblings.has(key)) invalid();
    if (active && (!inherited || searches)) {
      if (kind === 'message' || kind == null) {
        if (row.role === 'user' && !Object.hasOwn(row,'agent')) steering = true;
        else if (!(row.role === 'assistant' && !steering && !returning && !Object.hasOwn(row,'agent') &&
            (row.status ?? 'completed') === 'completed' && Array.isArray(row.content) &&
            row.content.length && row.content.every(p => p?.type === 'output_text'))) invalid();
      } else if (registeredMcpTypes.includes(kind)) {
        if ((steering && kind !== 'mcp_approval_response') || (terminal && returning)) invalid();
      } else if (registeredAutomatic.includes(kind)) {
        if (steering) invalid();
      } else if (kind === 'multi_agent_call' || kind === 'program_output' || (child && kind.endsWith('_call'))) {
        if (steering) invalid();
      } else if (kind === 'reasoning' || kind === 'tool_search_call' || kind === 'program') {
        if (returning || automatic || steering) invalid();
      } else if (kind === 'additional_tools' || (call && (returning || steering))) invalid();
    }
    if (!active && (kind == null || (call && returning) ||
        ['message','additional_tools','reasoning','tool_search_call','program','multi_agent_call'].includes(kind)))
      returning = automatic = steering = false;
    if (kind === 'multi_agent_call') {
      waiting.add(key);
      queueAgentWait(agentWaits,row,key,id);
    } else if (kind === 'multi_agent_call_output') {
      waiting.delete(key);
      automatic = true;
      if (!waiting.size && !searches) steering = false;
    } else if (kind === 'mcp_approval_response' && active) {
      steering = true;
    } else if (registeredAutomatic.includes(kind) || terminal || kind === 'program_output') {
      automatic = true;
    } else if (kind === 'tool_search_call' && (row.status ?? 'completed') === 'completed') {
      ++searches;
    } else if (kind === 'tool_search_output' && row.status !== 'in_progress') {
      if (searches) --searches;
      // Discovery only flushes after the last synchronous sibling result.
      returning = !!(waiting.size || searches);
      if (!returning) automatic = steering = false;
    } else if ((registeredCalls.includes(kind) || registeredActions.includes(kind)) && !child) {
      if (!shortText(key,256)) invalid();
      if (discovery) {
        if (call) {
          if (siblings.has(key)) invalid();
          if (callTypes.includes(kind)) callItem({...row,id:row.id ?? 'shape_only'},id);
          siblings.set(key,row);
        } else {
          const target = siblings.get(key);
          if (!target || kind !== target.type+'_output') invalid();
          if (registeredCalls.includes(kind) &&
              ((row.caller != null && (row.caller.type !== 'direct' || !keys(row.caller,['type']))) ||
               (typeof row.output !== 'string' && !Array.isArray(row.output)) ||
               ['name','namespace'].some(k => row[k] != null && row[k] !== (target[k] ?? '')))) invalid();
          siblings.set(key,null);
        }
      }
      if (call) {
        if (row.async !== true) waiting.add(key);
      } else {
        waiting.delete(key);
        returning = true;
        if (!waiting.size && !searches) steering = false;
      }
    } else if (inherited && kind === 'message' && row.role === 'user') steering = active;
  }
  const aliases = new Map();
  for (const item of prior) {
    if (item?.type === 'local_shell_call') {
      const pair = [item.id,item.call_id];
      if (tail.length && pair.some(alias => !shortText(alias,256) || aliases.has(alias))) invalid();
      for (const alias of pair) if (typeof alias === 'string') aliases.set(alias,item.call_id);
    }
    observe(item,true);
  }
  const pending = new Map(), projected = [], calls = [], inferred = [];
  const storedCalls = new Set();
  for (const [i, source] of sources.entries()) {
    let row = rows[i];
    const reference = itemReference(source) || projectedResult(source);
    const kind = row?.type;
    if (registeredHistory.includes(kind) && !registeredActions.includes(kind) && !registeredMcpTypes.includes(kind))
      row = registeredHistoryItem(row,id);
    if (kind === 'additional_tools' || kind === 'tool_search_output') {
      if (checkTools) checkTools(row.tools,reference);
      else validateRegisteredPublicTools(row.tools,id,false,reference);
    }
    if (row?.id != null) {
      if (!applicationId(row.id) || ids.has(row.id)) invalid();
      ids.add(row.id);
    }
    const call = callTypes.includes(kind);
    if (kind === 'program' || kind === 'multi_agent_call') {
      if (seen.has(row.call_id)) invalid();
      seen.add(row.call_id);
    }
    if (kind === 'tool_search_call' && (row.status ?? 'completed') === 'completed') {
      if ((row.execution ?? 'client') === 'client') {
        if (!shortText(row.call_id,256) || seen.has(row.call_id)) invalid();
        seen.add(row.call_id);
      }
    }
    if (!registeredCalls.includes(kind)) {
      observe(registeredActions.includes(kind) ? registeredAction(row,id,reference,pending,seen,aliases) : row);
      projected.push(reference && !materialize ? source : row);
      continue;
    }
    if (!object(row) || !storedToolJson(row) || Object.hasOwn(row,'created_by') ||
        (row.caller != null && row.caller.type !== 'program' && !isDeepStrictEqual(row.caller,{type:'direct'})) ||
        (kind !== 'function_call_output' && Object.hasOwn(row,'id') && row.id == null)) invalid();
    const view = {...row,id:row.id ?? 'shape_only'};
    if (kind.startsWith('custom_')) {
      if (Object.hasOwn(row,'status')) invalid();
    } else if (kind === 'function_call_output' && row.status == null) {
      view.status = 'completed';
    } else {
      if (Object.hasOwn(row,'status') && row.status !== 'completed') invalid();
      view.status = 'completed';
    }
    let key = row.call_id;
    if (kind === 'function_call_output') {
      for (const field of ['name','namespace']) if (view[field] == null) delete view[field];
      if (key == null) {
        // Match locally, then include inherited rivals at the original slot.
        const matches = [...pending.values()].filter(t => t.type === 'function_call' &&
          t.caller?.caller_id === row.caller?.caller_id && ['name','namespace'].every(f => view[f] == null || view[f] === (t[f] ?? '')));
        if (row.id != null || matches.length !== 1) invalid();
        key = view.call_id = matches[0].call_id;
        row = {...row,call_id:key};
        if (programRows) programRows[i] = row;
        inferred.push(calls.length);
      }
    }
    if (!shortText(key,256) || !responseReference(view)) invalid();
    if (call) {
      if (seen.has(key) || !toolName(row.name) ||
          (Object.hasOwn(row,'namespace') && !toolName(row.namespace))) invalid();
      seen.add(key);
      pending.set(key,row);
      if (reference) storedCalls.add(key);
    } else {
      const target = pending.get(key);
      if (!target || target.type + '_output' !== kind ||
          ['name','namespace'].some(f => Object.hasOwn(view,f) && view[f] !== (target[f] ?? ''))) invalid();
      if (storedCalls.has(key)) {
        // A referenced invocation has a private contract. It needs a saved pair.
        if (!reference) invalid();
      } else if (kind === 'function_call_output' && row.caller?.type !== 'program') {
        outputs?.set(key,row.output);
      }
      pending.delete(key);
    }
    observe(row);
    projected.push(reference && !materialize ? source : row);
    calls.push(view);
  }
  if (pending.size) invalid();
  if (inferred.length) {
    const posted = {...request};
    delete posted.prompt;
    checkPendingTargets(prior,posted,history,calls,inferred,new Map(),id);
  }
  if (programRows) pendingProgramChildren([...prior,...programRows],id,undefined,new Map());
  // Legacy local results bind to aliases registered before their position.
  // Resolve on the private batch only.
  const local = new Map();
  if (tail.length) for (const row of prior) {
    if (row?.type === 'local_shell_call' && waiting.has(row.call_id)) local.set(row.call_id,row);
  }
  for (const [index,row] of tail.entries()) {
    if (['local_shell_call','local_shell_call_output'].includes(row.type)) {
      const source = request.input[index];
      const reference = itemReference(source) || (projectedResult(source) && row !== source);
      observe(registeredAction(row,id,reference,local,seen,aliases));
    } else observe(row);
  }
  // The tool-only follow-up validates submitted results separately.
  if (discovery && !materialize && waiting.size) invalid();
  return projected;
}


// Check a retained file_search without accessing a vector store.
function registeredFileSearch(tool, id, top, local = false) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid registered file search declaration', id); };
  // Only top-level REST comparisons can omit eq. Preserve the exact
  // input-item shape and the caller's original registration.
  const shape = top && object(tool.filters) && !Object.hasOwn(tool.filters,'type') ?
    {...tool,filters:{...tool.filters,type:'eq'}} : tool;
  const view = {type:'additional_tools',id:'shape_only',role:'developer',tools:[shape]};
  if (!storedToolJson(tool,local) || !writeReference(local ? searchShape(view) : view,[])) invalid();
  const stores = tool.vector_store_ids;
  if (stores.length > 16 || new Set(stores).size !== stores.length ||
      stores.some(k => !applicationId(k) || !k.startsWith('vs_'))) invalid();
  fileLimit(tool,id,!local,local);
  const hybrid = tool.ranking_options?.hybrid_search;
  if (hybrid && (!Number.isFinite(hybrid.embedding_weight) || !Number.isFinite(hybrid.text_weight) ||
      hybrid.embedding_weight < 0 || hybrid.text_weight < 0 ||
      !(hybrid.embedding_weight || hybrid.text_weight))) invalid();
}

const directSelections = ['code_interpreter','local_shell','shell','apply_patch',
  'programmatic_tool_calling',...computerTools];

// Only types present in the new group replace a prior direct-call slot.
function registeredDirectSlots(tools, id, isPublic) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid registered action declaration',id); };
  const slots = {};
  for (const tool of tools) {
    const kind = tool?.type;
    if (!directSelections.includes(kind)) continue;
    if (!object(tool) || Object.hasOwn(slots,kind)) invalid();
    const {allowed_callers:callers} = tool;
    if (callers != null && (!Array.isArray(callers) || !callers.length ||
        callers.some(v => !['direct','programmatic'].includes(v)) || new Set(callers).size !== callers.length)) invalid();
    // Validate closed field sets even when a later group supersedes this one.
    const view = {type:'additional_tools',id:'shape_only',role:'developer',tools:[tool]};
    if (!storedToolJson(tool) || !writeReference(view,[])) invalid();
    slots[kind] = callers == null || callers.includes('direct');
    if (computerTools.includes(kind)) computerDeclaration(tool,id);
    let container;
    if (kind === 'shell') {
      const env = tool.environment;
      if (env?.type === 'local' && env.skills?.length > 200) invalid();
      container = env?.type === 'container_reference' ? env.container_id : env;
    } else if (kind === 'code_interpreter') container = tool.container;
    else continue;
    if (typeof container === 'string' && (!applicationId(container) || !container.startsWith('cntr_'))) invalid();
    const policy = container?.network_policy;
    if (policy?.domain_secrets?.length && (isPublic ||
        policy.domain_secrets.some(g => !g.domain || !policy.allowed_domains.includes(g.domain)))) invalid();
  }
  checkDirectSlots(slots,id);
  return slots;
}

function checkDirectSlots(slots, id) {
  // Both computer declarations address the same native tool.
  if (computerTools.every(kind => Object.hasOwn(slots,kind)))
    throw new ResponseStreamProtocolError('Duplicate computer tool',id);
}

function registeredWebSearch(tool, id, top) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid registered web search declaration',id); };
  if (!storedToolJson(tool)) invalid();
  let shape = tool;
  // Preview REST accepts the flag but always uses live access. Stored
  // preview items do not carry this field.
  if (top && tool.type.startsWith('web_search_preview') && Object.hasOwn(tool,'external_web_access')) {
    if (typeof tool.external_web_access !== 'boolean') invalid();
    shape = {...tool};
    delete shape.external_web_access;
  }
  const view = {type:'additional_tools',id:'shape_only',role:'developer',tools:[shape]};
  if (!writeReference(view,[])) invalid();
  webLimit(tool,id);
}

export function registeredSearchType(type) {
  return type === 'file_search' || webSearchTypes.includes(type);
}

// Internal to the response and follow-up readers. Validate registration
// originals even when a live request supplies a replacement tools array.
export function validateRegisteredPublicTools(tools, id, top = false, local = false) {
  return registeredPublicGroup(tools,id,top,local).actions;
}

function registeredPublicGroup(tools, id, top = false, local = false, history = []) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid registered tool declaration', id); };
  if (!Array.isArray(tools) || tools.length > 128) invalid();
  const labels = new Set();
  for (const tool of tools) {
    if (tool?.type === 'namespace' && Array.isArray(tool.tools) && tool.tools.some(t => t?.type === 'mcp' || directSelections.includes(t?.type) || registeredSearchType(t?.type))) invalid();
    if (tool?.type === 'file_search') {
      registeredFileSearch(tool,id,top,local);
      continue;
    }
    if (webSearchTypes.includes(tool?.type)) {
      registeredWebSearch(tool,id,top);
      continue;
    }
    if (tool?.type !== 'mcp') continue;
    // Unlike a redacted live request, the retained declaration needs one
    // endpoint and no credentials. Do not normalize the saved identity.
    const view = {type:'additional_tools',id:'shape_only',role:'developer',tools:[tool]};
    if (!storedToolJson(tool) || !writeReference(view,[]) || !shortText(tool.server_label,256) ||
        labels.has(tool.server_label) || mcpTargetPin(tool,id,false) == null ||
        (Object.hasOwn(tool,'authorization') && tool.authorization !== '') ||
        (tool.headers != null && Object.keys(tool.headers).length) ||
        new TextEncoder().encode(tool.server_description ?? '').length > 65536 ||
        new TextEncoder().encode(JSON.stringify(tool)).length > (1 << 20)) invalid();
    labels.add(tool.server_label);
    if (Object.hasOwn(tool,'tunnel_id') && !shortText(tool.tunnel_id,256)) invalid();
    if (Object.hasOwn(tool,'server_url')) {
      const url = tool.server_url;
      if (url.length > 8192 || /[^\x21-\x7e]|\\/.test(url)) invalid();
      const authority = /^https?:\/\/[^/?#]+/.exec(url.toLowerCase());
      if (!authority) invalid();
      webHost(authority[0] + '/', id);
    }
    toolRows([tool],id);
    new McpPolicy(tool,id);
  }
  return {actions:registeredDirectSlots(tools,id,true), clients:registeredClients(tools,id,top,history)};
}

// Resolve the public MCP, search and action choices visible at registration, before overrides.
// References can add declarations at invocation, never retroactively.
export function validateRegisteredPublicCatalog(definition, id) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid registered tool selection', id); };
  // Match the registry before live overrides. Expanded text, runtime variables
  // and the other turn have separate budgets.
  let size;
  try {
    size = Buffer.byteLength(JSON.stringify(definition, (_, value) => {
      if (typeof value === 'number' && !Number.isFinite(value)) throw new TypeError();
      return value;
    }));
  } catch {
    throw new ResponseStreamProtocolError('Invalid registered prompt definition', id);
  }
  if (size > 256 * 1024) {
    throw new ResponseStreamProtocolError('Registered prompt definition exceeds 256 KiB', id);
  }
  const {request:settings} = definition;
  const fields = new Set([...registeredKeys,'input','text','tools','tool_choice','parallel_tool_calls',
    'max_tool_calls','top_logprobs','include']);
  if (Object.keys(definition).some(k => !['api','request','variables'].includes(k)) ||
      Object.keys(settings).some(k => !fields.has(k))) {
    throw new ResponseStreamProtocolError('Invalid registered prompt definition fields', id);
  }
  // A live replacement cannot repair invalid selectors or limits at registration.
  toolSettings(settings,id,true);
  if (scoreOptions(settings,id)[1].some(k => !retrievalFields.has(k))) {
    throw new ResponseStreamProtocolError('Invalid registered prompt selectors', id);
  }
  const tools = Object.hasOwn(settings,'tools') ? settings.tools : [];
  const history = Array.isArray(settings.input) ? settings.input : [];
  if (history.length > 512) invalid();
  const {actions,clients} = registeredPublicGroup(tools,id,true,false,history);
  checkCatalogCapacity(tools,history,id);
  const active = new Map();
  let files = tools.filter(t => t?.type === 'file_search').length;
  // Replace by exact type. Expand choices by family, including dated aliases.
  const web = new Map(webSearchTypes.map(k => [k,tools.filter(t => t?.type === k).length]));
  for (const tool of tools) {
    if (tool?.type !== 'mcp') continue;
    if (!tool.defer_loading) active.set(tool.server_label,tool);
  }
  if (Array.isArray(settings.input)) {
    for (const row of settings.input) {
      if (row?.type !== 'additional_tools' && row?.type !== 'tool_search_output') continue;
      const {actions:slot,clients:additions} = registeredPublicGroup(row.tools,id);
      if (Object.keys(slot).length || additions.size) {
        if (row.type === 'additional_tools' || (row.status ?? 'completed') === 'completed') {
          checkDirectSlots(Object.assign(actions,slot),id);
          for (const [key,t] of additions) clients.set(key,t);
        }
      }
      for (const tool of row.tools) {
        if (web.has(tool?.type)) {
          if (row.type === 'additional_tools' || (row.status ?? 'completed') === 'completed') {
            web.set(tool.type,web.get(tool.type) || 1);
          }
        }
        if (tool?.type === 'file_search') {
          if (row.type === 'additional_tools' || (row.status ?? 'completed') === 'completed') files ||= 1;
        }
        if (tool?.type !== 'mcp') continue;
        if (row.type === 'additional_tools' || (row.status ?? 'completed') === 'completed') {
          active.set(tool.server_label,tool);
        }
      }
    }
  }
  const choice = Object.hasOwn(settings,'tool_choice') ? settings.tool_choice : 'auto';
  const selectors = registeredSelectors(choice,id);
  registeredHostedSelection(selectors,files,web,actions,true,id);
  registeredClientSelection(selectors,clients,id,{registration:true});
  for (const selector of selectors) {
    if (selector?.type !== 'mcp') continue;
    const {server_label:label,name} = selector;
    if (Object.keys(selector).some(k => !['type','server_label','name'].includes(k)) ||
        !active.has(label) || (name != null && !nonempty(name))) invalid();
    const policy = new McpPolicy(active.get(label),id);
    if (!policy.direct || (name != null && !policy.allowed(name,null))) invalid();
  }
}

function promptCatalog(version, id) {
  if (version == null) return null;
  const settings = version.definition?.request;
  if (!object(settings)) throw new ResponseStreamProtocolError('Invalid registered prompt catalog', id);
  // Check the registered definition itself. Even an identical echo cannot
  // make a duplicate or malformed search configuration valid.
  const tools = Object.hasOwn(settings,'tools') ? settings.tools : [];
  validateRegisteredPublicCatalog(version.definition,id);
  let search = false;
  for (const tool of tools) {
    if (tool?.type !== 'tool_search') continue;
    if (search || !storedToolJson(tool) ||
        Object.keys(tool).some(k => !['type','execution','description','parameters'].includes(k)) ||
        (Object.hasOwn(tool,'execution') && !['server','client'].includes(tool.execution)) ||
        (tool.description != null && typeof tool.description !== 'string') ||
        (tool.parameters != null && typeof tool.parameters !== 'boolean' && !object(tool.parameters))) {
      throw new ResponseStreamProtocolError('Invalid registered search configuration', id);
    }
    search = true;
  }
  // Include the template's user message in the cursor even for an empty string.
  const rows = typeof settings.input === 'string' ? [{role:'user',content:settings.input}] : (settings.input ?? []);
  if (!Array.isArray(rows) || rows.length > 512) {
    throw new ResponseStreamProtocolError('Invalid registered prompt input', id);
  }
  const prefix = [];
  for (const row of rows) {
    if (itemReference(row) || registeredLiteral(row?.type)) {
      prefix.push(row);
    } else if (row?.type === 'additional_tools') {
      if (row.role !== 'developer' || !Array.isArray(row.tools)) {
        throw new ResponseStreamProtocolError('Invalid registered declaration', id);
      }
      prefix.push(row);
    } else if (row?.type === 'message' || (row?.type == null && row?.role)) {
      // Message order affects both the pending batch and cursor identity.
      prefix.push(row);
    } else {
      // An unverified row cannot erase the catalog or the cursor binding.
      throw new ResponseStreamProtocolError('Unverified registered prompt context', id);
    }
  }
  // Partial score-only records cannot prove the absence of tools.
  const fields = ['tools','tool_choice','parallel_tool_calls','max_tool_calls','prompt_cache_options'];
  const defaults = Object.fromEntries(fields.filter(k => Object.hasOwn(settings,k)).map(k => [k,settings[k]]));
  if (object(version.definition.variables)) defaults.tools ??= [];
  return prefix.length || Object.keys(defaults).length ? [defaults,prefix] : null;
}

function registeredRequest(request, id, toolHistory, promptVersion, outputs) {
  // Use the same private prefix for parent validation and submitted targets.
  const registered = promptCatalog(promptVersion,id);
  request = withPromptText(request,promptVersion);
  // The same batch check binds waits and children resolved without a template.
  if (!registered && historyHas(agentHistoryRow,[],null,toolHistory))
    resolveRegisteredCalls([],request,toolHistory,id);
  if (registered) {
    const prefix = resolveRegisteredCalls(registered[1],request,toolHistory,id,{outputs,defaults:registered[0]});
    request = withRegisteredDefaults(request, registered);
    // Partial records can constrain choice without proving a full catalog.
    if (Object.hasOwn(registered[0],'tools')) delete request.prompt;
    const rows = typeof request.input === 'string' ? [{role:'user',content:request.input}] :
      (request.input ?? []);
    if (!Array.isArray(rows)) throw new ResponseStreamProtocolError('Invalid registered request input', id);
    request.input = [...prefix,...rows];
  }
  return request;
}

function callsFor(request, suffix = false, id, mcpApprovalRequests, toolHistory, retrievalInclude, promptVersion) {
  // A GET can expose stored results that the original creation did not select.
  const projection = request == null ? null :
    new Set(retrievalInclude ?? request.include ?? []);
  const outputs = new Map();
  request = registeredRequest(request,id,toolHistory,promptVersion,outputs);
  const { tools, tool_choice: choice } = request ?? {};
  const single = request?.parallel_tool_calls === false;
  // A reasoning item can prevent catalog projection without affecting cache options.
  const cache = request?.prompt_cache_options ?? promptVersion?.definition.request.prompt_cache_options;
  const prewarm = cache?.prewarm === true;
  // The local catalog needs an empty input. Never rewrite the original
  // submission or its checkpoint signature.
  const source = request?.input === undefined && freshInput(request) ? {...request, input:[]} : request;
  const registered = promptVersion?.definition.request.input;
  // Empty registered versions also bind this turn. Score-only records do not.
  const count = Array.isArray(registered) && registered.length ? registered.length :
    object(promptVersion?.definition.variables) ? 0 : null;
  const catalog = new Catalog(source ?? {},id,mcpApprovalRequests,toolHistory,outputs,count);
  if (request && Object.hasOwn(request,'tool_choice')) checkOriginalChoice(catalog,choice,id);
  const plain = tools == null && choice == null && !single && !prewarm &&
    request?.max_tool_calls == null && !catalog.approvals.decisions.size;
  const { permits, named, required } = callSelection(catalog, choice);
  return new Calls(catalog, permits, suffix, { single: single || named, required, prewarm, plain, projection });
}

function checkOriginalChoice(catalog, choice, id) {
  // Resolve the original selection before discovery changes the directory.
  const selectors = registeredSelectors(choice,id);
  const known = catalog.clientCatalogComplete && catalog.knownPrefix && catalog.hasInput;
  if (!selectors.length) {
    if (known && choice === 'required' && !catalog.appendAgentTools &&
        !catalog.program && !catalog.execution && !catalog.fileLimits.length && !catalog.webLimits.length &&
        ![...catalog.actions.values()].some(owners => owners.includes('direct')) &&
        !catalog.active.some(row => ['function','custom'].includes(row.type) && row.direct) &&
        ![...catalog.loadedMcp].some(label => catalog.mcp.get(label).selectable))
      throw new ResponseStreamProtocolError('Required tool choice has no callable tool',id);
    return;
  }
  const clients = new Map(catalog.active.filter(row => ['function','custom'].includes(row.type))
    .map(row => [slot(row),row]));
  const actions = Object.fromEntries([...catalog.actions].map(([k,owners]) => [k,owners.includes('direct')]));
  actions.programmatic_tool_calling = catalog.program;
  const web = new Map([...webSearchTypes].map(k => [k,0]));
  for (const row of catalog.webLimits) {
    const kind = row.preview ? 'web_search_preview' : 'web_search';
    web.set(kind,web.get(kind)+1);
  }
  registeredClientSelection(selectors,clients,id,{known});
  registeredHostedSelection(selectors,catalog.fileLimits.length,web,actions,known,id);
  const selected = new Set(), servers = new Map();
  for (const item of selectors) {
    let kind = item.type;
    if (kind === 'mcp') {
      const label = item.server_label, name = item.name ?? null;
      const fields = Object.hasOwn(item,'name') ? ['type','server_label','name'] : ['type','server_label'];
      if (!keys(item,fields) || !shortText(label,256) || (name !== null && !shortText(name,256)))
        throw new ResponseStreamProtocolError('Invalid MCP selector',id);
      const seen = servers.get(label) ?? new Set();
      if (seen.has(null) || seen.has(name) || (name === null && seen.size))
        throw new ResponseStreamProtocolError('Duplicate MCP selector',id);
      servers.set(label,seen.add(name));
      if (known) {
        const policy = catalog.mcp.get(label);
        if (!catalog.loadedMcp.has(label) || !policy?.selectable || (name !== null && !policy.allowed(name,null)))
          throw new ResponseStreamProtocolError('MCP selector conflicts with request',id);
      }
      continue;
    }
    if (web.has(kind)) kind = kind.startsWith('web_search_preview') ? 'web_search_preview' : 'web_search';
    const key = JSON.stringify([kind,item.name]);
    if (selected.has(key)) throw new ResponseStreamProtocolError('Duplicate tool selector',id);
    selected.add(key);
  }
}


function callSelection(catalog, choice) {
  let selectors = null;
  const local = catalog.shellEnv?.local;
  const directTypes = local ? [...directTools, 'shell'] : directTools;
  const named = directTypes.includes(choice?.type);
  // A hosted action or program can satisfy required without a direct call.
  const directOnly = catalog.directOnly && !catalog.appendAgentTools && (!catalog.shellEnv || local);
  let required = named || (choice === 'required' && catalog.closed && directOnly);
  if (choice === 'none') selectors = [];
  else if (choice?.type === 'allowed_tools') {
    selectors = Array.isArray(choice.tools) ? choice.tools : [];
    required = choice.mode === 'required' && selectors.every(t => directTypes.includes(t?.type));
  } else if (choice?.type != null) {
    // A forced hosted tool is also an allowlist for new direct calls.
    selectors = [choice];
  }
  if (selectors) {
    // PlanGeneration appends agent operations only for auto or required.
    catalog.agentEnabled = false;
    catalog.mcpChoices = selectors.filter(t => t?.type === 'mcp').map(t => [t.server_label, t.name]);
  }
  selectors = selectors?.map(item => [item?.type, item?.name]);
  if (selectors) {
    catalog.actionChoices = selectors.map(([type]) => type);
    if (!selectors.some(([type]) => type === 'programmatic_tool_calling')) catalog.program = false;
    catalog.blocked = !selectors.some(([type]) => type === 'tool_search');
  }
  function resolve([type, target], candidate) {
    const members = catalog.active.filter(t => t.type === type && catalog.loaded.has(slot(t)));
    if (!catalog.clientCatalogComplete && !catalog.loaded.has(slot(candidate))) members.push(candidate);
    const matches = clientMatches(members,target);
    return matches.length === 1 ? matches[0] : null;
  }
  function permits([kind, , , name, namespace, asynchronous, owner, parent], parents) {
    const family = kind === 'function_call' ? 'function' : 'custom';
    // A resumed program has a sealed catalog from its original turn.
    if (owner === 'program' && catalog.priorPrograms.has(parent)) return parents.has(parent);
    let candidate = { type: family, name, namespace };
    if (catalog.reservedAgentFunction({...candidate,direct:owner !== 'program'})) return false;
    if (catalog.clientCatalogComplete || catalog.loaded.has(slot({ name, namespace }))) {
      const found = catalog.active.filter(t => t.type === family && t.name === name && t.namespace === namespace);
      if (found.length !== 1 || asynchronous !== found[0].async) return false;
      if (owner === 'program') {
        return found[0].child && (!catalog.closed || (catalog.program && parents.has(parent)));
      }
      if (!found[0].direct) return false;
      candidate = found[0];
    }
    return owner === 'program' || selectors == null || selectors.some(
      choice => family === choice[0] && resolve(choice, candidate) === candidate);
  }
  return { permits, named, required };
}

function directoryOnly(output) {
  // MCP directories may be published before generation or prewarm.
  return Array.isArray(output) && output.every(item => item?.type === 'mcp_list_tools');
}

function refused(output) {
  const visible = output.filter(item => !['reasoning','mcp_list_tools'].includes(item?.type) &&
    !(item?.type === 'message' && ((item.agent != null && item.agent.agent_name !== 'root') ||
      item.phase === 'commentary')));
  const [item] = visible;
  const parts = item?.content;
  return visible.length === 1 && item?.type === 'message' && item.role === 'assistant' &&
    (item.status == null || item.status === 'completed') &&
    Array.isArray(parts) && parts.length === 1 && parts[0]?.type === 'refusal' &&
    nonempty(parts[0].refusal) && parts[0].refusal.trim() !== '';
}

// Match fragments by output position. Parallel calls can share a tool name.
class Calls {
  constructor(catalog, permits, suffix, { single, required, prewarm, plain, projection }) {
    this.projection = projection;
    this.catalog = catalog;
    this.plain = plain;
    this.permits = permits;
    this.suffix = suffix;
    this.single = single;
    this.required = required;
    // A missing directory cannot waive a requirement to make a call this turn.
    this.requiredAny = catalog.requireDispatch;
    this.prewarm = prewarm;
    this.legacyFailure = false;
    this.rows = new Map();
    this.intervals = new Map();
    this.eventOrder = 0;
    this.managedEvents = [];
    this.size = 0;
  }
  restrictPrompt(resource, policy, id) {
    // Only narrow an omitted option. Never install tools from the response.
    const seen = policy.promptTools;
    if (!seen) return;
    const choice = resource.tool_choice;
    if (policy.choice == null && Object.hasOwn(seen, 'tool_choice')) {
      if (choice == null) throw new ResponseStreamProtocolError('Missing resolved prompt tool choice', id);
      const { permits, named, required } = callSelection(this.catalog, choice);
      this.permits = permits;
      this.required = required;
      this.catalog.forceFirst ||= choice === 'required';
      this.catalog.constrained ||= choice?.type != null;
      this.single ||= named;
      if (required) this.plain = false;
      if (choice === 'none') this.catalog.agentEnabled = false;
    }
    if (choice === 'required' || (choice?.type === 'allowed_tools' && choice.mode === 'required')) {
      this.requiredAny = true;
      this.plain = false;
    }
    // The public cache options omit the template's prewarm flag.
    if (policy.mayPrewarm && directoryOnly(resource.output) &&
        resource.usage?.output_tokens === 0) this.prewarm = true;
    if (seen.parallel_tool_calls === false) {
      this.single = true;
      this.catalog.parallel = false;
      this.catalog.constrained = true;
    }
    if (['json_object', 'json_schema'].includes(seen.format)) this.catalog.constrained = true;
    if (seen.max_tool_calls != null) this.catalog.maxCalls = Math.min(this.catalog.maxCalls, seen.max_tool_calls);
  }
  accept(kind, event, id) {
    ++this.eventOrder; // Include intervening non-tool events.
    // A legacy interrupted owner may leave only a sequence-zero failure.
    if (kind === 'response.failed' && event.sequence_number === 0) this.legacyFailure = true;
    const argument = argEvents.get(kind);
    const hosted = hostedEvents.get(kind);
    const managed = managedPrefix(event.item);
    if (!argument && !hosted && (!['response.output_item.added', 'response.output_item.done'].includes(kind) ||
        (!managed && !dispatchTypes.includes(event.item?.type)))) return false;
    const index = event.output_index;
    if (!validSequence(index) || index >= 512) {
      throw new ResponseStreamProtocolError('Invalid tool output index', id);
    }
    // A call without its item.added in a contiguous suffix started
    // before every other event we can see, including hosted completions.
    const start = this.suffix && kind !== 'response.output_item.added' ? 0 : this.eventOrder;
    if (!this.intervals.has(index)) this.intervals.set(index, { start });
    if (kind === 'response.output_item.done') this.intervals.get(index).end = this.eventOrder;
    const previous = this.rows.has(index);
    const row = this.rows.get(index) ?? { parts: [] };
    this.rows.set(index, row);
    if (row.done) throw new ResponseStreamProtocolError('Event after tool completion', id);
    let data;
    if (managed || row.managed) {
      const key = kind.endsWith('.added') ? 'start' : 'done';
      if (!managed || hosted || argument || (previous && (!row.managed || key === 'start'))) {
        throw new ResponseStreamProtocolError('Conflicting managed function event', id);
      }
      row.managed = true;
      row[key] = managedSnapshot(event.item, managed, id);
      this.managedEvents.push({ index, key, position: this.eventOrder });
      data = JSON.stringify(row[key]);
    } else if (hosted) {
      if (previous && !row.snapshot) throw new ResponseStreamProtocolError('Hosted event replaces tool', id);
      data = hostedEvent(row, event, ...hosted, id);
      if (kind === 'response.mcp_call_arguments.done' && row.start?.type === 'mcp_call') {
        this.catalog.approvals.match([row.start.payload[0], data], id);
      }
    } else if (!argument && snapshotTypes.includes(event.item?.type)) {
      const key = kind.endsWith('.added') ? 'start' : 'done';
      if (previous && (!row.snapshot || key === 'start')) {
        throw new ResponseStreamProtocolError('Conflicting tool snapshot', id);
      }
      row.snapshot = true;
      row[key] = snapshotItem(event.item, id, this.catalog, this.projection);
      if (['multi_agent_call', 'multi_agent_call_output'].includes(event.item.type) &&
          agentOwner(event, id) !== agentOwner(event.item, id)) {
        throw new ResponseStreamProtocolError('Agent event owner differs from item', id);
      }
      if (event.item.type === 'mcp_call') {
        // Interrupted items remain diagnostic. Completed responses still
        // reject unfinished calls in checkNativeBudget.
        if (key === 'done' && ['in_progress', 'calling'].includes(row[key].status)) {
          throw new ResponseStreamProtocolError('Open MCP item marked done', id);
        }
        const partial = key === 'start' || row[key].status === 'incomplete';
        const decision = this.catalog.approvals.match(row[key].payload, id, partial);
        const receipt = mcpReceipt(event.item, id, decision);
        this.catalog.approvals.checkReceipt(row[key], receipt, id);
        if (key === 'done') row.receipt = receipt;
      }
      data = JSON.stringify(row[key]);
    } else if (row.snapshot) {
      throw new ResponseStreamProtocolError('Tool replaces snapshot', id);
    } else if (argument) {
      const [tool, action] = argument;
      const identity = [tool, event.item_id];
      if (row.end != null || (row.argument && !sameFields(row.argument, identity)) ||
          !shortText(event.item_id, 256)) {
        throw new ResponseStreamProtocolError('Conflicting tool argument event', id);
      }
      row.argument = identity;
      const field = tool === 'function_call' ? 'arguments' : 'input';
      data = action === 'delta' ? event.delta : event[field];
      if (typeof data !== 'string') throw new ResponseStreamProtocolError('Invalid tool argument data', id);
      callEventIdentity(row, event, id);
      if (action === 'done') row.end = data;
      else {
        if (data && row.programInput !== undefined) {
          throw new ResponseStreamProtocolError('Program child input was already published', id);
        }
        row.parts.push(data);
      }
    } else {
      const item = callItem(event.item, id);
      data = item.data;
      if (kind.endsWith('.added')) {
        if (previous) throw new ResponseStreamProtocolError('Duplicate or late tool start', id);
        row.start = item.identity;
        if (item.owner === 'program') row.programInput = data;
        else if (data || (item.status != null && item.status !== 'in_progress')) {
          throw new ResponseStreamProtocolError('Invalid direct tool start', id);
        }
      } else {
        if (item.status === 'in_progress' || (item.status === 'incomplete' && row.end != null)) {
          throw new ResponseStreamProtocolError('Invalid tool completion status', id);
        }
        row.done = item;
      }
      callEventIdentity(row, event, id);
    }
    if (/[\uD800-\uDFFF]/u.test(data)) throw new ResponseStreamProtocolError('Invalid tool text', id);
    this.size += Buffer.byteLength(data) + 1;
    if (this.size > 32 * 1024 * 1024) throw new ResponseStreamProtocolError('Tool stream capacity exceeded', id);
    return true;
  }
  interval(row, identity, data, id, { allowOpen, truncated = false }) {
    if (!row || (!row.start && !this.suffix) || (!row.done && !allowOpen) ||
        (row.end == null && !truncated && (row.done || !allowOpen) && (row.start || row.argument))) {
      throw new ResponseStreamProtocolError('Missing tool event', id);
    }
    if ((row.start && !sameFields(row.start, identity)) ||
        (row.done && (!sameFields(row.done.identity, identity) || row.done.data !== data)) ||
        (row.argument && !sameFields(row.argument, identity.slice(0, 2))) ||
        !matchesCallEcho(row, identity) || (row.end != null && row.end !== data)) {
      throw new ResponseStreamProtocolError('Tool call differs from terminal', id);
    }
    // A program child has no incremental argument, even on a suffix.
    if (identity[6] === 'program') {
      if ((row.programInput !== undefined && row.programInput !== data) || row.parts.some(Boolean)) {
        throw new ResponseStreamProtocolError('Program child input differs from terminal', id);
      }
      return;
    }
    if (!matchesSegment(row.parts.join(''), data, Boolean(row.start), row.end != null || truncated)) {
      throw new ResponseStreamProtocolError('Tool fragments differ from terminal', id);
    }
  }
  mcpCall(snapshot, row, item, receipts, id, partial = false) {
    const key = item.approval_request_id;
    const decision = this.catalog.approvals.match(snapshot.payload, id, partial) ??
      this.catalog.approvals.echoes.get(key);
    if (key != null) {
      if (receipts.has(key)) throw new ResponseStreamProtocolError('Duplicate MCP approval receipt', id);
      receipts.add(key);
    }
    const receipt = mcpReceipt(item, id, decision);
    this.catalog.approvals.checkReceipt(snapshot, receipt, id);
    if (row?.done && !isDeepStrictEqual(row.receipt, receipt)) {
      throw new ResponseStreamProtocolError('MCP receipt differs from terminal', id);
    }
  }
  interruptedMcp(row, item, directories, parents, receipts, id) {
    const snapshot = snapshotItem(item, id, this.catalog, this.projection);
    const { type, status, payload: [identity] } = snapshot;
    const partial = type === 'mcp_call' && ['in_progress', 'incomplete'].includes(status) && row?.end == null;
    this.catalog.verifyMcp(snapshot, directories, parents, id, partial);
    if (type === 'mcp_call') this.mcpCall(snapshot, row, item, receipts, id, partial);
    if (!row) return; // The journal may stop before the item is published.
    const { start, done } = row;
    if (!row.snapshot || (done && !isDeepStrictEqual(done, snapshot)) ||
        (start && (start.type !== type || start.id !== snapshot.id))) {
      throw new ResponseStreamProtocolError('MCP item differs from terminal', id);
    }
    if (start) {
      let opened = snapshot;
      if (type === 'mcp_call') {
        opened = { ...snapshot, status: 'in_progress', payload: [identity, start.payload[1]] };
      } else if (type === 'mcp_list_tools') {
        opened = { ...snapshot, payload: [identity, [null, []]] };
      }
      if (!isDeepStrictEqual(start, opened)) {
        throw new ResponseStreamProtocolError('MCP start differs from terminal', id);
      }
    }
    verifyHosted(row, snapshot, item, id);
  }
  managedInterval(results, id, stored) {
    // Compare the observed slice in wire order, across all atomic pairs.
    const seen = this.managedEvents;
    if (!seen.length) return;
    const expected = [];
    for (const end of results.keys()) {
      for (const index of [end - 1, end]) {
        for (const key of ['start', 'done']) expected.push({ index, key });
      }
    }
    const matches = (slot, item) => slot?.index === item.index && slot.key === item.key;
    const offset = this.suffix ? expected.findIndex(x => matches(x, seen[0])) : 0;
    // Other events may occur between whole checkpoints, never within one.
    if (offset < 0 || (offset % 4 && seen[0].position !== 1)) {
      throw new ResponseStreamProtocolError('Missing managed function event', id);
    }
    for (const [i, item] of seen.entries()) {
      const slot = offset + i;
      if (!matches(expected[slot], item) || (i && slot % 4 && item.position !== seen[i - 1].position + 1)) {
        throw new ResponseStreamProtocolError('Reordered managed function events', id);
      }
    }
    const end = offset + seen.length;
    if (end !== expected.length && (!stored || (end % 4 && seen.at(-1).position !== this.eventOrder))) {
      throw new ResponseStreamProtocolError('Missing managed function event', id);
    }
  }
  interrupted(output, id, state, stored) {
    // Bind the observed interval without parsing or dispatching partial calls.
    for (const [index, row] of this.rows) {
      if (row.snapshot && [row.start?.type, row.hosted?.[0], row.done?.type].some(t => mcpTypes.includes(t))) {
        if (!Array.isArray(output) || !mcpTypes.includes(output[index]?.type)) {
          throw new ResponseStreamProtocolError('MCP item missing from terminal', id);
        }
        continue; // Check visible MCP items in output order below.
      }
      if (!Array.isArray(output) || !output[index]) {
        throw new ResponseStreamProtocolError(`Tool missing from ${state} response`, id);
      }
      const item = output[index];
      const prefix = managedPrefix(item);
      if (row.managed) continue; // Bind both items in output order, including after a GET.
      if (row.snapshot) {
        const owner = [item.type, item.type === 'shell_call' ? null : item.id];
        if (!snapshotTypes.includes(item.type) || (row.hosted && !sameFields(row.hosted, owner)) ||
            (row.start && (row.start.type !== item.type || row.start.id !== item.id))) {
          throw new ResponseStreamProtocolError('Interrupted tool identity changed', id);
        }
        if (executionItems.includes(item.type)) {
          const snapshot = snapshotItem(item, id, this.catalog, this.projection);
          if ((row.done && !isDeepStrictEqual(row.done, snapshot)) ||
              (row.start && !isDeepStrictEqual(row.start, executionStart(snapshot)))) {
            throw new ResponseStreamProtocolError('Interrupted execution item changed', id);
          }
          verifyHosted(row, snapshot, item, id);
          continue;
        }
        if (searchTypes.includes(item.type)) continue; // Verify both snapshots and pairing in output order.
        if (item.type === 'apply_patch_call' && row.start) {
          const final = snapshotItem(item, id, this.catalog, this.projection);
          if ((row.start.parent != null || final.parent != null) && !isDeepStrictEqual(row.start, final)) {
            throw new ResponseStreamProtocolError('Interrupted program patch changed', id);
          }
        }
        const immutable = programTypes.includes(item.type);
        const expected = row.done ?? (immutable ? row.start : null);
        if (expected && !isDeepStrictEqual(expected, snapshotItem(item, id, this.catalog, this.projection))) {
          throw new ResponseStreamProtocolError('Tool snapshot differs from terminal', id);
        }
      } else {
        if (prefix || !callTypes.includes(item.type)) {
          throw new ResponseStreamProtocolError(`Missing ${state} call`, id);
        }
        const { identity, data, status } = callItem(item, id);
        if ((row.done && row.done.status !== status) || (status === 'incomplete' && row.end != null)) {
          throw new ResponseStreamProtocolError(`${state[0].toUpperCase()}${state.slice(1)} call status changed`, id);
        }
        // CloseItem truncates without arguments/input.done. ProjectValue removes
        // status from both public custom items, checked for equality above.
        const projected = item.type === 'custom_tool_call' && status === undefined;
        const truncated = state === 'incomplete' && Boolean(row.done) &&
          (status === 'incomplete' || projected);
        // An incomplete stream still closes observed calls. A GET can
        // bridge missing events, and failures can stop mid-item.
        this.interval(row, identity, data, id, { allowOpen: stored || state !== 'incomplete', truncated });
      }
    }
  }
  verify(resource, id, stored) {
    if (this.catalog.origins?.has(id)) throw new ResponseStreamProtocolError('Reused original program response ID', id);
    const interrupted = resource.status !== 'completed';
    const running = ['queued', 'in_progress'].includes(resource.status);
    if (this.prewarm && ['completed','incomplete'].includes(resource.status) &&
        (!directoryOnly(resource.output) || resource.output_text || resource.q4t_audio != null ||
         (resource.usage != null && resource.usage.output_tokens !== 0))) {
      throw new ResponseStreamProtocolError('Unexpected prewarm output', id);
    }
    if (interrupted) {
      this.interrupted(resource.output, id, resource.status, stored);
      if (!Array.isArray(resource.output)) return;
    }
    if (!Array.isArray(resource.output) || resource.output.length > 512) {
      throw new ResponseStreamProtocolError('Invalid response output', id);
    }
    const ids = new Set(), receipts = new Set(), parents = new Set(this.catalog.priorPrograms);
    const directories = new Map(this.catalog.priorDirectories);
    for (const parent of this.catalog.endedPrograms) parents.delete(parent);
    const callIds = new Set([...parents, ...this.catalog.endedPrograms]);
    // Partial direct diagnostics still reserve their visible IDs.
    const interruptedIds = new Map();
    if (interrupted) {
      for (const key of visibleClientIds(resource.output)) {
        interruptedIds.set(key, (interruptedIds.get(key) ?? 0) + 1);
      }
    }
    const programs = new Map(this.catalog.dispatches);
    const declared = new Set(resource.output.filter(t => t?.type === 'program').map(t => t.call_id));
    const pendingPrograms = new Set(this.catalog.pendingPrograms);
    const programEvents = new Map();
    const observed = (parent, index) => {
      // A suffix can omit the parent, never reverse two observed items.
      const interval = this.intervals.get(index);
      if (!interval) return;
      if (programEvents.has(parent) && !(programEvents.get(parent) < interval.start)) {
        throw new ResponseStreamProtocolError('Program events out of order', id);
      }
      programEvents.set(parent, interval.end);
    };
    const requireParent = parent => {
      if (!parents.has(parent)) {
        if (this.catalog.programHistoryComplete || callIds.has(parent) || declared.has(parent)) {
          throw new ResponseStreamProtocolError('Unexpected or ended program', id);
        }
        // An opaque prior turn can own a continuation without a new program item.
        parents.add(parent);
        callIds.add(parent);
      }
    };
    const program = snapshot => {
      if (snapshot.type === 'program') {
        if (this.catalog.program === false || (this.catalog.clientCatalogComplete && !this.catalog.program)) {
          throw new ResponseStreamProtocolError('Unexpected new program', id);
        }
        if (callIds.has(snapshot.call) || this.catalog.priorOwners.owners.has(snapshot.call)) {
          throw new ResponseStreamProtocolError('Duplicate program call', id);
        }
        parents.add(snapshot.call);
        if (this.outputBindings || this.capturePrograms) programs.set(snapshot.call, this.catalog.programOutputs());
      } else {
        requireParent(snapshot.call);
        if (pendingPrograms.has(snapshot.call) && snapshot.status === 'completed') {
          throw new ResponseStreamProtocolError('Program completed before child result', id);
        }
        parents.delete(snapshot.call);
      }
      callIds.add(snapshot.call);
    };
    const shell = item => {
      const { parent } = shellSource(item);
      if (parent == null && item.environment?.type === 'local' && ++direct > 1 && this.single) {
        throw new ResponseStreamProtocolError('Multiple direct calls',id);
      }
      if (!this.catalog.permitsAction('shell_call', parent)) {
        throw new ResponseStreamProtocolError('Shell call conflicts with request', id);
      }
    };
    let direct = 0, matched = 0, pending = null, otherCalls;
    const managed = new Map(), conditional = new Map();
    for (const [index, item] of resource.output.entries()) {
      // History has a single item ID namespace across messages and tools.
      if (['mcp_list_tools', 'tool_search_call', 'message', 'reasoning'].includes(item?.type)) {
        this.catalog.outgoingMcp.clear();
      }
      if (typeof item?.id === 'string') {
        if (ids.has(item.id)) throw new ResponseStreamProtocolError('Duplicate output item ID', id);
        ids.add(item.id);
      }
      const row = this.rows.get(index);
      const prefix = managedPrefix(item);
      if (prefix) {
        const snapshot = managedSnapshot(item, prefix, id);
        this.catalog.checkAgentContinuation(id, false);
        const [type, , , name, call, data] = snapshot;
        if (this.catalog.closed || (prefix.startsWith('agentop_') && !this.catalog.agentEnabled)) {
          throw new ResponseStreamProtocolError('Unexpected managed function identity', id);
        }
        if (row) {
          if (!row.managed || !sameFields(row.start ?? snapshot, snapshot) ||
              !sameFields(row.done ?? snapshot, snapshot) || (!row.start && !this.suffix) || (!row.done && !stored)) {
            throw new ResponseStreamProtocolError('Managed function differs from terminal', id);
          }
          matched++;
        } else if (!stored && !this.suffix && !this.legacyFailure) {
          throw new ResponseStreamProtocolError('Missing managed function event', id);
        }
        // The writer publishes a contiguous pair in one checkpoint.
        if (type === 'function_call') {
          if (!otherCalls) {
            otherCalls = new Set(visibleClientIds(resource.output));
            for (const other of resource.output) {
              if (['multi_agent_call', 'shell_call', 'program', 'mcp_call'].includes(other?.type)) {
                otherCalls.add(other.type === 'mcp_call' ? other.id : other.call_id);
              }
            }
          }
          if (pending || callIds.has(call) || otherCalls.has(call) || this.catalog.priorOwners.owners.has(call)) {
            throw new ResponseStreamProtocolError('Duplicate managed function call', id);
          }
          jsonObject(data, id, 'managed arguments');
          callIds.add(call);
          pending = [prefix, name, call];
        } else {
          if (!pending || !sameFields(pending, [prefix, name, call])) {
            throw new ResponseStreamProtocolError('Unpaired managed function result', id);
          }
          managed.set(index, managedCharge(prefix, data, id));
          pending = null;
        }
        continue;
      }
      if (pending || row?.managed) throw new ResponseStreamProtocolError('Missing managed function result', id);
      // An interrupted call is diagnostic, but its visible parent must
      // still be live. Client results arrive on the next request.
      // A diagnostic lookup or suffix may have no prior item events.
      if (interrupted && callTypes.includes(item?.type)) checkCallOrigin(item, id);
      if (programTypes.includes(item?.type)) observed(item.call_id, index);
      if ([...callTypes, 'apply_patch_call', 'shell_call', 'shell_call_output'].includes(item?.type) &&
          item.caller?.type === 'program') {
        const parent = item.caller.caller_id;
        if (!shortText(parent, 256)) throw new ResponseStreamProtocolError('Invalid program caller', id);
        requireParent(parent);
        observed(parent, index);
        if ([...callTypes, 'apply_patch_call'].includes(item.type) ||
            (item.type === 'shell_call' && item.environment?.type === 'local')) pendingPrograms.add(parent);
        if (interrupted && item.type === 'apply_patch_call') {
          const snapshot = snapshotItem(item, id, this.catalog, this.projection);
          if (snapshot.status !== 'completed' || !this.catalog.permitsAction(item.type, parent)) {
            throw new ResponseStreamProtocolError('Client action conflicts with request', id);
          }
        }
        if (interrupted && callTypes.includes(item.type)) {
          const { identity, data } = callItem(item, id);
          if (!this.permits(identity, parents)) {
            throw new ResponseStreamProtocolError('Tool call conflicts with the request', id);
          }
          if (this.catalog.dispatches && this.catalog.priorPrograms.has(parent)) {
            this.catalog.arguments(identity, data, id);
          }
        }
        if (interrupted && (callTypes.includes(item.type) || item.type === 'apply_patch_call')) {
          const key = item.call_id;
          if (callIds.has(key) || this.catalog.priorOwners.owners.has(key) || interruptedIds.get(key) !== 1) {
            throw new ResponseStreamProtocolError('Duplicate interrupted program child', id);
          }
          callIds.add(key);
        }
      }
      // A new root search, agent, interpreter or hosted shell after a
      // search result proves a continuation with budget left. Program
      // children and MCP may still belong to the same batch.
      if (this.catalog.agentDiscovery &&
          ([...hostedSearch,'tool_search_call','multi_agent_call'].includes(item?.type) ||
           (item?.type === 'code_interpreter_call' && !/^ci_p_[0-9a-f]{56}$/.test(item.id)) ||
           (item?.type === 'shell_call' && this.catalog.shellEnv && !this.catalog.shellEnv.local &&
            item.caller?.type !== 'program'))) {
        this.catalog.checkAgentContinuation(id, false);
      }
      // A live checkpoint can publish program children and MCP receipts
      // while unrelated hosted actions are still open.
      if (running && ![...mcpTypes, ...programTypes, ...searchTypes].includes(item?.type)) continue;
      if (interrupted && !searchTypes.includes(item?.type)) {
        if (resource.status === 'incomplete' && callTypes.includes(item?.type) &&
            item.status === 'in_progress') {
          throw new ResponseStreamProtocolError('Unfinished tool in incomplete response', id);
        }
        if (item?.type === 'code_interpreter_call' && !['completed', 'failed', 'incomplete'].includes(item.status)) {
          throw new ResponseStreamProtocolError('Unfinished interpreter in terminal', id);
        }
        if (programTypes.includes(item?.type)) {
          const snapshot = snapshotItem(item, id, this.catalog, this.projection);
          if (row && (!row.snapshot || (row.start && !isDeepStrictEqual(row.start, snapshot)) ||
              (row.done && !isDeepStrictEqual(row.done, snapshot)))) {
            throw new ResponseStreamProtocolError('Program differs from terminal', id);
          }
          program(snapshot);
        }
        if (mcpTypes.includes(item?.type)) {
          this.interruptedMcp(row, item, directories, parents, receipts, id);
        }
        if (item?.type === 'shell_call' && item.status === 'completed') {
          snapshotItem(item, id, this.catalog, this.projection);
          shell(item);
        }
        // A later failure does not change the visibility of a completed tool.
        if (![...hostedSearch, 'code_interpreter_call', 'shell_call_output',
          'multi_agent_call', 'multi_agent_call_output'].includes(item?.type)) continue;
        const receipt = snapshotItem(item, id, this.catalog, this.projection);
        if ([...hostedSearch, 'code_interpreter_call'].includes(item.type) &&
            !this.catalog.permitsHosted(item.type, item.id, parents)) {
          throw new ResponseStreamProtocolError('Hosted call conflicts with request', id);
        }
        const { start, done } = this.rows.get(index) ?? {};
        if ((done && !isDeepStrictEqual(done, receipt)) || (start &&
            ['multi_agent_call', 'multi_agent_call_output'].includes(item.type) && !isDeepStrictEqual(start, receipt))) {
          throw new ResponseStreamProtocolError('Hosted result differs from terminal', id);
        }
        if (start && receipt.type === 'web_search_call') {
          const [identity, [action]] = receipt.payload;
          const opened = { ...receipt, status: 'in_progress', payload: [identity, [action, null]] };
          if (!isDeepStrictEqual(start, opened)) {
            throw new ResponseStreamProtocolError('Web action differs from terminal', id);
          }
        }
        continue;
      }
      if (snapshotTypes.includes(item?.type)) {
        const snapshot = snapshotItem(item, id, this.catalog, this.projection);
        if (item.type !== 'program_output' && callIds.has(snapshot.call)) {
          throw new ResponseStreamProtocolError('Duplicate tool snapshot identity', id);
        }
        if (row) {
          let start = snapshot;
          if (item.type === 'mcp_list_tools') {
            start = { ...snapshot, payload: [snapshot.payload[0], [null, []]] };
          } else if (item.type === 'computer_call' && row.start?.type === item.type) {
            // Opening events can omit the batch or checks, but cannot revise them.
            start = {...snapshot,status:'in_progress',payload:snapshot.payload.map(
              (value,i) => row.start.payload[i] == null ? null : value)};
          } else if (item.type === 'local_shell_call') {
            start = { ...snapshot, status: 'in_progress', payload: [[], {}, null, null, null] };
          } else if (item.type === 'apply_patch_call' && snapshot.parent == null) {
            // Program children are published complete in both events.
            start = { ...snapshot, status: 'in_progress' };
          } else if (item.type === 'tool_search_call') start = { ...snapshot, status: 'in_progress', payload: {} };
          else if (executionItems.includes(item.type)) start = executionStart(snapshot);
          else if (hostedRunning.includes(item.type)) {
            let [identity, data] = snapshot.payload;
            if (item.type === 'file_search_call') data = null;
            else if (item.type === 'web_search_call') data = [data[0], null];
            else if (item.type === 'mcp_call' && row.start?.type === item.type) {
              data = row.start.payload[1]; // Resumed calls can start with complete arguments.
            }
            start = { ...snapshot, status: 'in_progress', payload: [identity, data] };
          }
          const openFailure = resource.status === 'failed' && item.type === 'tool_search_call' &&
            snapshot.status === 'incomplete' && keys(snapshot.payload, []);
          if (!row.snapshot || (row.start && !isDeepStrictEqual(row.start, start)) ||
              (row.done && !isDeepStrictEqual(row.done, snapshot)) ||
              (!row.start && !this.suffix) || (!row.done && !stored && !openFailure)) {
            throw new ResponseStreamProtocolError('Tool snapshot differs from terminal', id);
          }
          if (hostedTypes.includes(item.type)) verifyHosted(row, snapshot, item, id);
          else if (row.hosted) throw new ResponseStreamProtocolError('Hosted event replaces snapshot', id);
          matched++;
        } else if (!stored && !this.suffix && !(this.legacyFailure && searchTypes.includes(item.type))) {
          throw new ResponseStreamProtocolError('Missing tool snapshot', id);
        }
        if (mcpTypes.includes(item.type)) this.catalog.verifyMcp(snapshot, directories, parents, id);
        if (item.type === 'mcp_call') this.mcpCall(snapshot, row, item, receipts, id);
        if (actionTypes.includes(item.type)) {
          if (snapshot.parent == null) direct++;
          const computer = item.type === 'computer_call' ? snapshot.payload[0] : null;
          if (snapshot.status !== 'completed' || !this.catalog.permitsAction(item.type, snapshot.parent, computer) ||
              (this.single && direct > 1)) {
            throw new ResponseStreamProtocolError('Client action conflicts with request', id);
          }
        } else if (item.type === 'shell_call') {
          shell(item);
        } else if (hostedSearch.includes(item.type) || item.type === 'code_interpreter_call') {
          if (!this.catalog.permitsHosted(item.type, item.id, parents)) {
            throw new ResponseStreamProtocolError('Hosted call conflicts with request', id);
          }
        } else if (programTypes.includes(item.type)) {
          program(snapshot);
        } else if (searchTypes.includes(item.type)) {
          const allowStart = ['in_progress', 'cancelled'].includes(resource.status) && !row?.done;
          this.catalog.search(snapshot, id, allowStart, Object.hasOwn(resource, 'created_at'));
        }
        if (snapshot.call != null) callIds.add(snapshot.call);
        continue;
      }
      if (!callTypes.includes(item?.type)) continue;
      if (row?.snapshot) throw new ResponseStreamProtocolError('Snapshot replaced by tool call', id);
      const { identity, data, status, owner } = callItem(item, id);
      if (!this.permits(identity, parents)) {
        throw new ResponseStreamProtocolError('Tool call conflicts with the request', id);
      }
      // Count the full terminal, including items before a saved cursor.
      if (owner === 'direct' && ++direct > 1 && this.single) {
        throw new ResponseStreamProtocolError('Multiple direct tool calls forbidden', id);
      }
      if (callIds.has(item.call_id) || (status != null && status !== 'completed')) {
        throw new ResponseStreamProtocolError('Duplicate or unfinished tool call', id);
      }
      const pendingCheck = this.catalog.arguments(identity, data, id);
      if (pendingCheck) conditional.set(index, pendingCheck);
      if (this.outputBindings) {
        // A later search can change the same slot. Save this call's binding now.
        const [kind, , call, name, namespace, asynchronous, , parent] = identity;
        const key = slot({ name, namespace });
        let schema;
        if (parent != null) {
          schema = programDeclaration(programs, identity, id)?.output;
        } else {
          if (!this.catalog.resultSlots.has(key)) throw new ResponseStreamProtocolError('Missing original tool declaration', id);
          if (kind === 'function_call') schema = this.catalog.schemas.get(key).output;
        }
        this.outputBindings.set(call, { kind, name, namespace, asynchronous, parent, schema });
      }
      callIds.add(item.call_id);
      if (!row && (stored || this.suffix || (this.plain && !this.catalog.closed))) continue;
      this.interval(row, identity, data, id, { allowOpen: stored });
      if (row.done && row.done.status != null && row.done.status !== 'completed') {
        throw new ResponseStreamProtocolError('Tool call differs from terminal', id);
      }
      matched++;
    }
    // An opaque history can explain a receipt, but cannot make its ID pending again.
    if (receipts.size && resource.output.some(t => t?.type === 'mcp_approval_request' && receipts.has(t.id))) {
      throw new ResponseStreamProtocolError('MCP proposal already has a receipt', id);
    }
    if (running) return;
    checkShellPairs(resource.output, this.catalog, declared, id, interrupted, this.rows);
    if (this.capturePrograms) {
      for (const key of declared) this.capturePrograms.set(key, programs.get(key));
    }
    if (this.outputBindings) {
      for (const [key, { parent }] of this.outputBindings) {
        if (parent != null && !parents.has(parent)) this.outputBindings.delete(key);
      }
    }
    // Completed server searches and their results share one checkpoint.
    if (this.catalog.pending.length) throw new ResponseStreamProtocolError('Missing server search output', id);
    if (pending) throw new ResponseStreamProtocolError('Missing managed function result', id);
    this.managedInterval(managed, id, stored);
    if (this.catalog.agentEnabled) checkAgentReceipts(resource.output, id, managed, interrupted);
    if (!interrupted && !this.prewarm) {
      for (const key of this.catalog.approvals.decisions.keys()) {
        if (!receipts.has(key)) throw new ResponseStreamProtocolError('Missing MCP approval receipt', id);
      }
    }
    const exhausted = checkNativeBudget(resource.output, this.catalog.maxCalls, id, managed,
      this.catalog.mcpRequiresProgram, conditional, this.intervals, interrupted);
    this.catalog.checkAgentContinuation(id, exhausted);
    if (interrupted) return;
    if (matched !== this.rows.size) throw new ResponseStreamProtocolError('Tool missing from terminal', id);
    if (this.required && !this.prewarm && !direct && !refused(resource.output)) {
      throw new ResponseStreamProtocolError('Required direct tool call missing', id);
    }
    if (this.requiredAny && !this.prewarm && !refused(resource.output) &&
        !resource.output.some(item => dispatchTypes.includes(item?.type) && item.type !== 'mcp_list_tools')) {
      throw new ResponseStreamProtocolError('Required tool call missing', id);
    }
  }
}

function schemaRef(root, ref, invalid) {
  if (typeof ref !== 'string' || !ref.startsWith('#')) invalid();
  let pointer;
  try { pointer = decodeURIComponent(ref.slice(1)); }
  catch { invalid(); }
  if (!pointer) return root;
  if (!pointer.startsWith('/') || /~(?![01])/.test(pointer)) invalid();
  let node = root;
  for (const token of pointer.slice(1).split('/')) {
    const key = token.replaceAll('~1', '/').replaceAll('~0', '~');
    if (Array.isArray(node)) {
      if (!/^(?:0|[1-9][0-9]{0,19})$/.test(key) || Number(key) >= node.length) invalid();
      node = node[Number(key)];
    } else {
      if (!object(node) || !Object.hasOwn(node, key)) invalid();
      node = node[key];
    }
  }
  return node;
}

// Check root references and freeze all constraints before the first event.
function answerFormat(request, id, promptVersion) {
  request = withPromptText(request,promptVersion);
  const fmt = request?.text?.format;
  if (fmt == null || fmt.type === 'text') return null;
  const visited = new Set();
  if (fmt.type === 'json_object') return { kind: fmt.type, schema: null };
  if (fmt.type !== 'json_schema') throw new ResponseStreamProtocolError('Invalid response text format', id);
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid response schema root', id); };
  const root = fmt.schema;
  let node = root;
  for (;;) {
    if (!object(node) || visited.has(node)) invalid();
    if (Object.hasOwn(node, 'required')) {
      if (!Array.isArray(node.required) || node.required.some(k => typeof k !== 'string')) invalid();
    }
    if (node.additionalProperties === false) {
      const props = Object.hasOwn(node, 'properties') ? node.properties : {};
      if (!object(props)) invalid();
    }
    if (!Object.hasOwn(node, '$ref')) return { kind: fmt.type, schema: structuredClone(root) };
    visited.add(node);
    if (visited.size > 64) invalid();
    node = schemaRef(root, node.$ref, invalid);
  }
}

// Compare the original token with the decimal sent by the SDK. In particular,
// JSON.parse rounds 3.00000000000000001 to the integer 3.
class DecimalToken {
  constructor(token, invalid) {
    const [mantissa, exponent = '0'] = token.replace(/^-/, '').toLowerCase().split('e');
    if (Math.abs(Number(exponent)) > 1000000) invalid();
    const fraction = (mantissa.split('.')[1] ?? '').length;
    const digits = mantissa.replace('.', '').replace(/^0+/, '');
    let end = digits.length;
    while (end && digits[end - 1] === '0') end--;
    this.digits = digits.slice(0, end);
    this.sign = !end ? 0 : token.startsWith('-') ? -1 : 1;
    this.power = end ? Number(exponent) - fraction + digits.length - end : 0;
  }
  compare(other) {
    if (this.sign !== other.sign) return this.sign - other.sign;
    const order = this.digits.length + this.power - other.digits.length - other.power;
    if (order) return order * this.sign;
    const a = this.digits, b = other.digits;
    // Neither coefficient has a trailing zero, so a proper prefix is smaller.
    return a === b ? 0 : a < b ? -this.sign : this.sign;
  }
  multipleOf(other) {
    if (other.sign <= 0) return false;
    if (!this.sign) return true;
    if (this.power < other.power) return false;
    const divisor = BigInt(other.digits);
    let remainder = BigInt(this.digits) % divisor, factor = 10n;
    for (let e = this.power - other.power; e; e >>>= 1) {
      if (e & 1) remainder = remainder * factor % divisor;
      factor = factor * factor % divisor;
    }
    return !remainder;
  }
}

function jsonObject(text, id, label = 'structured response', exact = true) {
  return receiptJson(text, id, label, object, exact);
}

// Chat integer fields use IsExactJsonInteger's signed 32-bit exponent.
// A zero coefficient never requires expansion. Keep declaration limits for
// other tokens and never infer a zero coefficient from a rounded Number.
const zeroExponent = /^-?0(?:\.0+)?[eE]([+-]?\d+)$/;
function chatNumberToken(token) {
  const zero = zeroExponent.exec(token);
  return zero && Number(zero[1]) >= -2147483648 && Number(zero[1]) <= 2147483647 ? '0' : token;
}

function markWireNumber(lossy, row, key, token) {
  if (!lossy.has(row)) lossy.set(row, new Map());
  lossy.get(row).set(key, token);
}

function receiptJson(text, id, label, rootType, exact = true, stringLimit = 16 << 20, widths = null,
  chatLossy = null) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid ' + label + ' JSON', id); };
  // Check syntax first. Read keys and numbers from the source, independent of
  // object enumeration order, without ever changing the SDK payload.
  if (typeof text !== 'string') invalid();
  try { if (!rootType(JSON.parse(text))) invalid(); }
  catch { invalid(); }
  let root;
  const stack = [];
  let nodes = 0, pos = 0, bytes = 0, key;
  function add(value) {
    const parent = stack.at(-1);
    if (!parent) root = value;
    else if (Array.isArray(parent)) parent.push(value);
    else parent[key] = value;
  }
  while (pos < text.length) {
    const start = pos, c = text[pos++];
    if (c === '}' || c === ']') { stack.pop(); continue; }
    if (/[ \t\r\n,:]/.test(c)) continue;
    if (++nodes > 65536) invalid();
    if (c === '{' || c === '[') {
      if (stack.length >= 64) invalid();
      const value = c === '{' ? Object.create(null) : [];
      add(value);
      stack.push(value);
    } else if (c === '"') {
      while (text[pos] !== '"') {
        if (text[pos] === '\\') pos++;
        pos++;
      }
      const value = JSON.parse(text.slice(start, ++pos));
      bytes += Buffer.byteLength(value);
      if (bytes > stringLimit || /[\uD800-\uDFFF]/u.test(value)) invalid();
      while (/[ \t\r\n]/.test(text[pos])) pos++;
      if (text[pos] === ':') {
        if (Object.hasOwn(stack.at(-1), value)) invalid();
        key = value;
      } else add(value);
    } else {
      while (pos < text.length && /[0-9a-z.+E-]/.test(text[pos])) pos++;
      if (pos - start > 16384) invalid();
      if (c === 't' || c === 'f' || c === 'n') add(c === 'n' ? null : c === 't');
      else {
        const token = text.slice(start, pos);
        // Older revivers cannot expose the raw lexeme. Retain the same
        // deferred decision as the native reviver for large zero exponents.
        const number = exact ? new DecimalToken(token, !chatLossy ? invalid : () => {
          const parent = stack.at(-1);
          if (!parent || !zeroExponent.test(token)) invalid();
          markWireNumber(chatLossy, parent, Array.isArray(parent) ? String(parent.length) : key, token);
        }) : null;
        widths?.set(number, pos - start);
        add(number);
      }
    }
  }
  return root;
}

// Check visible structural and numeric constraints. Pattern/format stay in the worker.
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

function checkSchemaValue(data, root, id, reason) {
  const invalid = () => { throw new ResponseStreamProtocolError(reason, id); };
  let remaining = 8 * 1024 * 1024;
  function charge(cost) {
    remaining -= cost;
    if (remaining < 0) invalid();
  }
  function decimal(value) {
    if (!Number.isFinite(value)) invalid();
    return new DecimalToken(String(value), invalid);
  }
  function equal(value, expected) {
    charge(1);
    if (value instanceof DecimalToken) return Number.isFinite(expected) && !value.compare(decimal(expected));
    if (Array.isArray(value)) return Array.isArray(expected) && value.length === expected.length &&
      value.every((v, i) => equal(v, expected[i]));
    if (object(value)) return object(expected) && Object.keys(value).length === Object.keys(expected).length &&
      Object.keys(value).every(k => Object.hasOwn(expected, k) && equal(value[k], expected[k]));
    if (typeof value === 'string') charge(value.length);
    return value === expected;
  }
  function matches(value, node, hops = 0) {
    charge(1);
    if (typeof node === 'boolean') return node;
    if (!object(node) || hops >= 64) invalid();
    if (Object.hasOwn(node, '$ref') && !matches(value, schemaRef(root, node.$ref, invalid), hops + 1)) return false;
    if (node.anyOf && !node.anyOf.some(n => matches(value, n, hops + 1))) return false;
    if (Object.hasOwn(node, 'const') && !equal(value, node.const)) return false;
    if (node.enum && !node.enum.some(v => equal(value, v))) return false;
    const numeric = value instanceof DecimalToken;
    if (node.type != null) {
      const types = Array.isArray(node.type) ? node.type : [node.type];
      const kind = numeric ? 'number' : value === null ? 'null' : Array.isArray(value) ? 'array' : typeof value;
      if (!types.includes(kind) && !(numeric && types.includes('integer') && value.power >= 0)) return false;
    }
    if (numeric) {
      return (node.minimum == null || value.compare(decimal(node.minimum)) >= 0) &&
        (node.maximum == null || value.compare(decimal(node.maximum)) <= 0) &&
        (node.exclusiveMinimum == null || value.compare(decimal(node.exclusiveMinimum)) > 0) &&
        (node.exclusiveMaximum == null || value.compare(decimal(node.exclusiveMaximum)) < 0) &&
        (node.multipleOf == null || value.multipleOf(decimal(node.multipleOf)));
    }
    if (Array.isArray(value)) return value.length >= (node.minItems ?? 0) &&
      value.length <= (node.maxItems ?? Infinity) && value.every(v => matches(v, node.items ?? true));
    if (object(value)) {
      if (node.required?.some(k => !Object.hasOwn(value, k))) return false;
      const props = node.properties ?? {};
      return Object.keys(value).every(k => matches(value[k], Object.hasOwn(props, k) ?
        props[k] : node.additionalProperties ?? true));
    }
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
  try {
    if (matches(data, root)) return;
  } catch (error) {
    if (!(error instanceof TypeError || error instanceof RangeError)) throw error;
  }
  invalid();
}

// Finished hosted work continues to an answer. Only client handoffs can wait.
function endedPrograms(output) {
  return new Set(output.filter(t => t?.type === 'program_output' && typeof t.call_id === 'string')
    .map(t => t.call_id));
}

function awaitsClient(item, ended) {
  if (ended && item?.caller?.type === 'program' && ended.has(item.caller.caller_id)) return false;
  const kind = item?.type, status = item?.status;
  if (kind === 'mcp_approval_request') return status == null;
  if (callTypes.includes(kind)) return !managedPrefix(item) && (status == null || status === 'completed');
  if (status !== 'completed') return false;
  return actionTypes.includes(kind) ||
    (kind === 'tool_search_call' && item.execution === 'client') ||
    (kind === 'shell_call' && item.environment?.type === 'local');
}

// A child can be truncated even when the parent finishes normally.
function checkTextStates(resource, id) {
  if (!Array.isArray(resource.output)) return;
  const native = Object.hasOwn(resource, 'created_at');
  for (const item of resource.output) {
    if (!['message', 'reasoning'].includes(item?.type)) continue;
    const owner = agentOwner(item, id);
    if (!['completed', 'incomplete'].includes(resource.status)) continue;
    if (!native && !Object.hasOwn(item, 'status')) continue;
    const child = item.type === 'message' && owner != null && owner !== 'root';
    if (item.status !== 'completed' && !(item.status === 'incomplete' && (child || resource.status === 'incomplete'))) {
      throw new ResponseStreamProtocolError('Invalid terminal text item status', id);
    }
  }
}

// Check all speakers' visible text even on an incomplete terminal.
function checkProjection(resource, id) {
  const { output, output_text: projected } = resource;
  if (projected == null) return;
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid output_text projection', id); };
  if (typeof projected !== 'string' || !Array.isArray(output)) invalid();
  let offset = 0;
  for (const item of output) {
    if (item?.type !== 'message') continue;
    if (!Array.isArray(item.content)) invalid();
    for (const part of item.content) {
      if (part?.type !== 'output_text') continue;
      if (typeof part.text !== 'string' || !projected.startsWith(part.text, offset)) invalid();
      offset += part.text.length;
    }
  }
  if (offset !== projected.length) invalid();
}

function verifyAnswer(resource, id, format, calls) {
  if (resource.status !== 'completed') return;
  // A stored projection can identify a conflict even without the request.
  // Only the submitted format can validate or deliver the answer.
  const structured = format || ['json_schema', 'json_object'].includes(resource.text?.format?.type);
  const { output } = resource;
  if (!Array.isArray(output)) {
    if (!structured) return;
    throw new ResponseStreamProtocolError('Missing structured response output', id);
  }
  const ended = endedPrograms(output);
  const pending = output.some(item => awaitsClient(item, ended));
  if (!format && !pending) return;
  // Only the parent answers the request. Never parse the SDK aggregate.
  const check = new Messages(false);
  let parent, parts, blocked = false, commentaryRefused = false;
  const label = structured ? 'structured' : 'final';
  for (const item of output) {
    if (awaitsClient(item, ended)) {
      // ContinueAsyncTools permits a separate answer after an all-async
      // dispatch. An approval, client action or synchronous call must wait.
      if (parent || !callTypes.includes(item.type) || item.async !== true) blocked = true;
      continue;
    }
    if (item?.type !== 'message') continue;
    const content = check.content(item, id);
    const owner = check.speaker(item, id);
    if (owner == null || owner === 'root') {
      const declined = item.content.some(refusalMarker);
      if (pending && declined && !refused([item])) {
        throw new ResponseStreamProtocolError('Invalid refusal with client action', id);
      }
      if (item.phase === 'commentary') {
        if (parent) throw new ResponseStreamProtocolError(`Commentary after ${label} answer`, id);
        if (declined) commentaryRefused = true;
        continue;
      }
      // Plain tools can carry unphased explanatory text.
      if (!structured && !declined && item.phase == null) continue;
      if (parent || (item.status != null && item.status !== 'completed')) {
        throw new ResponseStreamProtocolError(`Missing or ambiguous ${label} response`, id);
      }
      parent = item;
      parts = content;
    }
  }
  if (parent && blocked) {
    const kind = structured ? 'Structured' : 'Final';
    throw new ResponseStreamProtocolError(`${kind} answer conflicts with client action`, id);
  }
  if (!format) return;
  if (!parent) {
    if (calls?.prewarm || pending) return;
    throw new ResponseStreamProtocolError('Missing or ambiguous structured response', id);
  }
  if (refused([parent])) return;
  if (parts.some(([type]) => type !== 'output_text')) {
    throw new ResponseStreamProtocolError('Structured answer mixed with refusal', id);
  }
  const text = parts.map(([, value]) => value).join('');
  if (!shortText(text, 1024 * 1024)) throw new ResponseStreamProtocolError('Invalid structured response text', id);
  const value = jsonObject(text, id, 'structured response', format.schema != null);
  if (format.schema != null) {
    checkSchemaValue(value, format.schema, id, 'Structured response fields differ from request');
  }
  // Keep the checked terminal for recovery. Later JSON cannot undo a refusal.
  return commentaryRefused ? null : text;
}

// Public ResponseErrorCode values from ResponsesFailureCode. Native reasons
// can travel in error.type. In-band error events have their own code space.
const failureCodes = new Set([
  'server_error', 'rate_limit_exceeded', 'invalid_prompt', 'data_residency_mismatch',
  'bio_policy', 'misalignment_policy_violation', 'vector_store_timeout', 'invalid_image',
  'invalid_image_format', 'invalid_base64_image', 'invalid_image_url', 'image_too_large',
  'image_too_small', 'image_parse_error', 'image_content_policy_violation', 'invalid_image_mode',
  'image_file_too_large', 'unsupported_image_media_type', 'empty_image_file',
  'failed_to_download_image', 'image_file_not_found',
]);

function checkTerminalDetails(resource, id) {
  const { status, error, incomplete_details: details } = resource;
  if ((status !== 'completed' && resource.completed_at != null) ||
      (status !== 'failed' && error != null) || (status !== 'incomplete' && details != null)) {
    throw new ResponseStreamProtocolError('Conflicting response terminal details', id);
  }
  // A projected event may carry only the ID and status.
  const native = Object.hasOwn(resource, 'created_at') && Object.hasOwn(resource, 'store');
  if (!native && !['error', 'incomplete_details', 'completed_at'].some(key => Object.hasOwn(resource, key))) return;
  if (status === 'failed') {
    if (!object(error) || !failureCodes.has(error.code) || (error.type != null && !nonempty(error.type)) ||
        ((resource.object === 'response' || Object.hasOwn(error, 'message')) && typeof error.message !== 'string')) {
      throw new ResponseStreamProtocolError('Invalid response failure details', id);
    }
  } else if (status === 'incomplete') {
    // Assistant prompt exhaustion has an empty object and no output reason.
    if (!object(details) || (details.reason != null && !['max_output_tokens', 'content_filter'].includes(details.reason))) {
      throw new ResponseStreamProtocolError('Invalid incomplete response details', id);
    }
  }
}

function checkResponseOrigin(id, context, known, {resource, origins, identity, snapshot} = {}) {
  if (!nonempty(id)) return; // The caller checks malformed and missing IDs.
  if (id === context.previous_response_id || id === resource?.previous_response_id ||
      (identity?.previous_response_id != null && identity.previous_response_id === toolDigest(id, known))) {
    throw new ResponseStreamProtocolError('Response reuses its previous response ID', known);
  }
  if (origins?.has(id)) throw new ResponseStreamProtocolError('Reused original program response ID', known);
  // A distinct ID may still belong to a different parent. Compare saved
  // digests and incoming frames to the normalized request.
  for (const key of ['previous_response_id', 'conversation']) {
    if (!Object.hasOwn(context, key)) continue;
    if (identity?.[key] != null && identity[key] !== toolDigest(context[key], known)) {
      throw new ResponseStreamProtocolError('Response context differs from request', known);
    }
    if (snapshot != null) checkContextField(resource, known, key, context[key], snapshot);
  }
}

function verifyTerminal(resource, id, { policy, sawOutput, speech, calls, messages, stored, context,
  format, probabilities, structuredText }) {
  if (!nonempty(id) || resource?.id !== id) {
    throw new ResponseStreamProtocolError('Invalid terminal response identity', id);
  }
  checkResponseOrigin(id, context, id, {resource});
  checkContext(resource, id, context, false, calls?.catalog.priorOwners);
  calls?.catalog.checkResultSources(resource, id, calls.projection);
  calls?.restrictPrompt(resource, context.toolPolicy, id);
  // Preserve projected stream notifications with no object tag or dispatchable tools.
  const dispatch = Array.isArray(resource.output) && resource.output.some(t => dispatchTypes.includes(t?.type) || managedPrefix(t));
  if (calls?.plain && !calls.rows.size && !dispatch) calls = null;
  if (resource.object !== 'response' && (stored || calls || Object.hasOwn(resource, 'object') || dispatch)) {
    throw new ResponseStreamProtocolError('Invalid terminal response object', id);
  }
  if (!storedTerminals.has(resource.status)) {
    throw new ResponseStreamProtocolError('Response has no terminal status', id);
  }
  checkTerminalDetails(resource, id);
  checkUsage(resource, id);
  review(resource, policy, id, sawOutput);
  checkProjection(resource, id);
  messages?.verifyPhases(resource.output, id, !stored && resource.status === 'completed');
  messages?.verify(resource, id, stored);
  if (messages) checkContainerOwners(resource, id, calls?.catalog.shells.calls);
  calls?.verify(resource, id, stored);
  calls?.catalog.approvals.checkLocal(id);
  if (calls) {
    checkFileCitations(resource, id);
    checkWebCitations(resource, id, calls.catalog);
  }
  checkTextStates(resource, id);
  probabilities?.verify(resource, id);
  const answer = verifyAnswer(resource, id, format, calls);
  const checked = verifyAudio(resource, id, speech, stored);
  return structuredText ? answer ?? null : checked;
}

function readResource(resource, { request, responseId = resource?.id, retrievalInclude,
  mcpApprovalRequests, toolHistory, legacyQueue, promptVersion } = {}, structuredText, outputBindings, approvalTargets,
  capturePrograms) {
  const context = requestContext(request, responseId, undefined, toolHistory, undefined, false, legacyQueue, promptVersion);
  const probabilities = Probabilities.forRequest(request, retrievalInclude, responseId, context.promptScores);
  const format = answerFormat(request, responseId, promptVersion);
  if (structuredText && !format) {
    throw new ResponseStreamProtocolError('Original structured text format required', responseId);
  }
  const messages = request && Array.isArray(resource?.output) && Object.hasOwn(resource, 'created_at')
    ? new Messages(false, probabilities, probabilities.include, retrievalInclude) : new ProjectedAnnotations(false);
  const calls = callsFor(request, false, responseId, mcpApprovalRequests, toolHistory,
    retrievalInclude ?? probabilities?.include, promptVersion);
  calls.outputBindings = outputBindings;
  calls.catalog.approvalTargets = approvalTargets;
  if (capturePrograms) {
    if (!calls.catalog.program || !calls.catalog.clientCatalogComplete || !calls.catalog.knownPrefix) {
      throw new ResponseStreamProtocolError('Incomplete original program catalog', responseId);
    }
    calls.capturePrograms = capturePrograms;
  }
  if (outputBindings || capturePrograms) calls.catalog.ambiguousOutputs = new Set();
  return verifyTerminal(resource, responseId, { messages, probabilities, policy:context.toolPolicy.review,
    context, format, structuredText, calls, stored: true,
    speech: request?.q4t_audio == null ? null : new Speech() });
}

/** Validate a final JSON or retrieved resource, returning the original SDK object. */
export function readResponseResource(resource, options) {
  return readResource(resource, options, false);
}

/** Return the parent's checked JSON verbatim, or null for a non-answer turn. */
export function responseStructuredText(resource, options) {
  return readResource(resource, options, true);
}

// Selection is not an execution receipt. Consult the application ledger on replay.
export function responseClientCalls(resource, options) {
  readResponseResource(resource, options);
  if (resource.status !== 'completed') return [];
  if (!Array.isArray(resource.output)) throw new ResponseStreamProtocolError('Missing response output', resource.id);
  const ended = endedPrograms(resource.output);
  return resource.output.filter(item => callTypes.includes(item?.type) && awaitsClient(item, ended));
}

function checkMcpSource(request, id) {
  // Invalid inputs must not be interpreted as an opaque prior turn.
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid original MCP request', id); };
  if (!object(request) || 'agent' in request || 'session' in request ||
      !['input', 'instructions', 'previous_response_id', 'conversation', 'prompt']
        .some(k => Object.hasOwn(request, k) && request[k] != null)) invalid();
  for (const key of ['previous_response_id', 'conversation']) {
    let value = request[key];
    if (value == null) continue;
    if (key === 'conversation' && keys(value, ['id'])) value = value.id;
    if (!applicationId(value)) invalid();
  }
  if ('tools' in request && (!Array.isArray(request.tools) ||
      request.tools.some(t => typeof t?.type !== 'string'))) invalid();
  if (!('input' in request) || typeof request.input === 'string' ||
      (request.input === null && request.prompt != null)) return;
  if (!Array.isArray(request.input)) invalid();
  for (const item of request.input) {
    if (itemReference(item)) {
      if (!applicationId(item?.id) || (!keys(item, ['id']) && !keys(item, ['id', 'type']))) invalid();
    } else if (item.type === 'compaction' && compactionId(item) == null) invalid();
  }
}

/** Only input goes into the next request. Keep mcpApprovalRequests locally for
 * receipt validation. The application owns authorization and its ledger. */
export function responseMcpDecisions(resource, decisions, options) {
  return reviewedDecisions(resource, decisions, options);
}

function reviewedDecisions(resource, decisions, options, bindings, targets) {
  const { responseId: id, request } = options ?? {};
  if (!applicationId(id) || !Array.isArray(decisions) || !decisions.length || decisions.length > 64) {
    throw new ResponseStreamProtocolError('Expected original request, response ID and MCP decisions', id);
  }
  checkMcpSource(request, id);
  // Omission means no input items here. Never modify the submitted body.
  readResource(resource, 'input' in request ? options : {...options, request:{...request, input:[]}},
    false, bindings, targets);
  if (resource.status !== 'completed' || !Array.isArray(resource.output)) {
    throw new ResponseStreamProtocolError('Expected completed MCP proposals', id);
  }

  const pending = new Map();
  const fields = ['type', 'id', 'server_label', 'name', 'arguments'];
  for (const decision of decisions) {
    if (!keys(decision, ['proposal', 'approve']) && !keys(decision, ['proposal', 'approve', 'reason'])) {
      throw new ResponseStreamProtocolError('Invalid MCP decision fields', id);
    }
    const { proposal, approve } = decision;
    if (!keys(proposal, fields) || !applicationId(proposal.id) ||
        pending.has(proposal.id) || typeof approve !== 'boolean') {
      throw new ResponseStreamProtocolError('Invalid or duplicate MCP decision', id);
    }
    const item = { type: 'mcp_approval_response', approval_request_id: proposal.id, approve };
    if (Object.hasOwn(decision, 'reason')) {
      const { reason } = decision;
      if (reason !== null && reason !== '' && !shortText(reason, 65536)) {
        throw new ResponseStreamProtocolError('Invalid MCP approval reason', id);
      }
      item.reason = reason;
    }
    pending.set(proposal.id, [{ ...proposal }, item]);
  }

  const input = [], mcpApprovalRequests = [];
  for (const current of resource.output) {
    if (current.type !== 'mcp_approval_request' || !pending.has(current.id)) continue;
    const [proposal, item] = pending.get(current.id);
    if (!keys(current, fields) || fields.some(k => proposal[k] !== current[k])) {
      throw new ResponseStreamProtocolError('Reviewed MCP proposal changed', id);
    }
    pending.delete(current.id);
    input.push(item);
    mcpApprovalRequests.push(proposal);
  }
  if (pending.size) throw new ResponseStreamProtocolError('Unknown MCP proposal', id);
  new McpApprovals(input, mcpApprovalRequests, id);
  return { input, mcpApprovalRequests };
}

/** Supply conversationId for direct appends only. No execution, sends or retries. */
export function responseToolOutputs(resource, results, options) {
  const { responseId: id, request, confirmedCallIds = [], conversationId } = options ?? {};
  const bindings = resultBindings(resource, results, options);
  if (conversationId != null) checkResultOwner(request, resource, conversationId, id);
  return boundResults(resource, results, confirmedCallIds, bindings, id,
    {append: conversationId != null, partialAppend: options.partialAppend});
}

function resultOwner(value, id) {
  if (keys(value, ['id'])) value = value.id;
  if (typeof value !== 'string' || !value)
    throw new ResponseStreamProtocolError('Tool submission differs from the original calls', id);
  return value;
}

function checkResultOwner(request, resource, conversation, id) {
  const destination = request.conversation == null ? null : resultOwner(request.conversation, id);
  if (conversation != null && (!applicationId(conversation) || conversation !== destination ||
      conversation !== resource.conversation?.id))
    throw new ResponseStreamProtocolError('Tool submission differs from the original calls', id);
}

function resultBindings(resource, results, options) {
  const { responseId: id, request } = options ?? {};
  if (!object(request) || typeof id !== 'string' || !id || !(results instanceof Map) || !results.size) {
    throw new ResponseStreamProtocolError('Expected original request, response ID and tool results', id);
  }
  const bindings = new Map();
  readResource(resource, options, false, bindings);
  return bindings;
}

function checkFunctionResult(output, schema, id) {
  if (schema != null && typeof output === 'string') {
    const parsed = receiptJson(output, id, 'tool result', () => true);
    checkSchemaValue(parsed, schema, id, 'Tool result differs from declaration');
  }
}

function boundResults(resource, results, confirmedCallIds, bindings, id,
    {immutableParent = false, append = false, partialAppend = false}) {
  if (typeof partialAppend !== 'boolean' || (partialAppend && !append) ||
      !(results instanceof Map) || !Array.isArray(confirmedCallIds)) {
    throw new ResponseStreamProtocolError('Invalid tool result mapping or confirmed calls', id);
  }
  const confirmed = new Set(confirmedCallIds);
  if (resource.status !== 'completed' || confirmed.size !== confirmedCallIds.length ||
      [...confirmed].some(key => results.has(key) || !bindings.has(key)) ||
      [...results.keys()].some(key => !bindings.has(key))) {
    throw new ResponseStreamProtocolError('Unknown, repeated or unfinished tool result', id);
  }
  const items = [];
  for (const [key, { kind, asynchronous, parent, schema }] of bindings) {
    // A sibling write never adds results to the specified parent.
    if (confirmed.has(key) && immutableParent && !asynchronous && parent == null) {
      throw new ResponseStreamProtocolError('Missing synchronous tool result for parent response', id);
    }
    // The caller may store a subset. Omitted calls remain pending for
    // target inference until actually confirmed by a previous receipt.
    if (confirmed.has(key) || ((asynchronous || partialAppend) && !results.has(key))) continue;
    if (!results.has(key)) throw new ResponseStreamProtocolError('Missing synchronous tool result', id);
    const type = kind + '_output';
    const output = results.get(key);
    checkResultContent(output, type, id, {strict:append});
    checkFunctionResult(output, schema, id);
    const item = { type, call_id: key, output: structuredClone(output) };
    if (parent != null) item.caller = { type: 'program', caller_id: parent };
    items.push(item);
  }
  if (append && items.length > 20)
    throw new ResponseStreamProtocolError('Too many items for a conversation append', id);
  return items;
}

// The original body still determines receipt and checkpoint identity.
export function reviewFollowupDecisions(parent, decisions, options, body, registration) {
  const targets = new Map();
  const batch = reviewedDecisions(parent,decisions,options,undefined,targets);
  checkApprovalTargets(body,batch.mcpApprovalRequests,targets,options.responseId,registration);
  return batch;
}

function checkApprovalTargets(body, proposals, targets, id, {defaults={}, template=[]} = {}) {
  const invalid = () => {
    throw new ResponseStreamProtocolError('Approval submission differs from the reviewed target', id);
  };
  const {tools = [], max_tool_calls:limit} = {...defaults,...body};
  if (limit != null && (!Number.isInteger(limit) || limit < proposals.length || limit > 2147483647)) invalid();
  toolRows(tools, id);
  const declarations = new Map();
  const deferred = new Set();
  for (const tool of tools) {
    if (tool?.type !== 'mcp') continue;
    const label = tool.server_label;
    if (!shortText(label, 256) || declarations.has(label)) invalid();
    declarations.set(label, new McpPolicy(tool, id));
    if (tool.defer_loading) deferred.add(label);
  }
  const activated = new Map();
  for (const row of template) {
    if (row.type === 'additional_tools' ||
        (row.type === 'tool_search_output' && (row.status ?? 'completed') === 'completed')) {
      for (const tool of row.tools) {
        if (tool.type === 'mcp') activated.set(tool.server_label, new McpPolicy(tool,id));
      }
    }
  }
  for (const proposal of proposals) {
    const label = proposal.server_label;
    const {original, direct, program, hint, history} = targets.get(proposal.id);
    if (!direct && !program) invalid();
    // Native history activations override eager declarations. Only a
    // sealed program can continue without a visible active definition.
    const posted = declarations.get(label);
    const current = activated.get(label) ?? history.get(label) ?? (deferred.has(label) ? undefined : posted);
    if (!current && !direct && !posted) continue;
    if (!current || original?.target == null) invalid();
    // A reused directory may hide the hint. Cover all original possibilities.
    const hints = hint == null ? [true, false] : [hint];
    // A superseded default is not a second explicit grant.
    for (const policy of [current, Object.hasOwn(body,'tools') ? posted : undefined]) {
      if (policy && (policy.target !== original.target ||
          (direct && !policy.direct) || (program && !policy.programmatic) ||
          hints.some(h => original.allowed(proposal.name, h) && !policy.allowed(proposal.name, h)))) invalid();
    }
  }
}

function resultNamespace(kind, space) {
  return kind === 'function_call_output' && space == null ? '' : space;
}

function submittedResultMatches(row, expected, {kind, name, namespace, parent}, append) {
  // Compare the actual input without projecting it into a stored item.
  // Non-null item IDs require a separate trusted original.
  if (parent == null && Object.hasOwn(row, 'caller'))
    expected.caller = row.caller === null ? null : {type:'direct'};
  if (kind === 'function_call') {
    if (Object.hasOwn(row, 'id')) expected.id = null;
    if (Object.hasOwn(row, 'name')) expected.name = row.name === null ? null : name;
    if (Object.hasOwn(row, 'namespace'))
      expected.namespace = row.namespace === null ? null : resultNamespace(expected.type, namespace);
    // Input status alone cannot confirm tool execution.
    if (Object.hasOwn(row, 'status')) {
      // Only completed function results can resume their program.
      if (![null, 'completed'].includes(row.status) &&
          ((parent != null && !append) || !['in_progress', 'incomplete'].includes(row.status))) return false;
      expected.status = row.status;
    }
  }
  return isDeepStrictEqual(row, expected);
}

function pendingFunctions(prefix, request, history, id, slots, start = 0) {
  const invalid = () => { throw new ResponseStreamProtocolError('Unproven pending function target', id); };
  if (['prompt','session','agent'].some(k => request[k] != null) ||
      (['previous_response_id','conversation'].some(k => request[k] != null) && !history?.inherited)) invalid();
  // Include outstanding asynchronous calls even when this write omits them.
  // ResolveFunctionOutputIds only considers persisted calls, before opening
  // a seal. Preserve the absolute indices used to bind submitted result slots.
  const seal = history?.sealed_prefix;
  const omitted = seal?.items.length ?? 0;
  const prior = [];
  for (const [index,item] of prefix.entries()) {
    if (index < omitted) continue;
    if (itemReference(item)) invalid();
    // Fresh encrypted reasoning has its own ciphertext. The saved seal
    // only proves the omitted prefix, never a pending result target.
    if (item.type === 'compaction' && (!compactionId(item) || (index === omitted && !seal))) invalid();
    if (item.type === 'reasoning' && item.encrypted_content != null &&
        (!applicationId(item.id) || typeof item.encrypted_content !== 'string' || !item.encrypted_content)) invalid();
    if (!callTypes.includes(item.type) && item.type !== 'function_call_output') continue;
    const row = {type:item.type, call_id:item.call_id};
    if (slots && index >= start && item.type === 'function_call_output' && item.call_id == null && item.id == null) {
      slots.set(prior.length,index);
      Object.assign(row,{name:item.name,namespace:item.namespace});
    } else if (!shortText(item.call_id,256)) invalid();
    const caller = item.caller;
    if (caller != null) {
      if (!isDeepStrictEqual(caller, {type:'direct'}) &&
          !(keys(caller,['type','caller_id']) && caller.type === 'program' && shortText(caller.caller_id,256))) invalid();
      row.caller = caller;
    }
    if (item.type === 'function_call') {
      if (!toolName(item.name) || (item.namespace != null && !toolName(item.namespace)) ||
          !['completed','in_progress','incomplete'].includes(item.status ?? 'completed')) invalid();
      Object.assign(row, {name:item.name,namespace:item.namespace ?? '',status:item.status ?? 'completed'});
    }
    prior.push(row);
  }
  return prior;
}

function checkPendingTargets(prefix, request, history, outputs, inferred, confirmed, id) {
  const invalid = () => { throw new ResponseStreamProtocolError('Unproven pending function target', id); };
  const prior = pendingFunctions(prefix,request,history,id);
  for (const [call_id,caller] of confirmed) prior.push({type:'function_call_output',call_id,caller});
  const positions = new Set(inferred.map(i => prior.length + i));
  if (!writeInferredTargets([...prior, ...outputs], positions, new Map())) invalid();
}

function resultPageItem(row, id, append) {
  // Match CanonicalItem and the destination view without editing the write.
  const expected = {...row,id};
  if (row.type === 'function_call_output') {
    for (const name of ['name','namespace']) if (expected[name] == null) delete expected[name];
    expected.status ??= 'completed';
  } else if (!append) {
    expected.status = 'completed';
  }
  return expected;
}

function submissionRows(rows, targets, resource, request, history, bindings, confirmed, mutable, append, id,
                        promptVersion) {
  if (targets == null) return rows;
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid saved tool submission targets', id); };
  if (!object(targets) || Object.keys(targets).some(k => !['call_ids','stored_items','resolved_items'].includes(k)) ||
      !rows.every(object)) invalid();
  try { if (!storedToolJson(targets)) invalid(); } catch { invalid(); }
  const submitted = rows.filter(row => row.type !== 'mcp_approval_response');
  const {call_ids:keys,stored_items:stored,resolved_items:observed} = targets;
  if (!Array.isArray(keys) || !keys.length || keys.length !== submitted.length ||
      !Array.from(keys).every(key => shortText(key,256)) || new Set(keys).size !== keys.length) invalid();
  if (Object.hasOwn(targets,'stored_items') &&
      (!Array.isArray(stored) || !stored.length || stored.length > submitted.length)) invalid();
  const originals = new Map();
  for (const saved of stored ?? []) {
    if (!object(saved) || !applicationId(saved.id) || originals.has(saved.id)) invalid();
    originals.set(saved.id,saved);
  }
  if (Object.hasOwn(targets,'resolved_items') && (!Array.isArray(observed) || observed.length !== keys.length)) invalid();
  if (mutable && !observed && submitted.some(row => row.call_id == null)) invalid();
  const checked = [], inferred = [], ids = new Set();
  request = registeredRequest(request,id,history,promptVersion);
  let inputs = toolInputs(request,history,id);
  if (typeof inputs === 'string' || (inputs === undefined && freshInput(request))) inputs = [];
  if (!Array.isArray(inputs) || inputs.length + resource.output.length + rows.length > 4096) invalid();
  const prefix = [...inputs,...resource.output];
  // Item IDs must be unique across the entire known prefix, independently of call IDs.
  for (const item of prefix) {
    if (item?.id == null) continue;
    if (!applicationId(item.id) || ids.has(item.id)) invalid();
    ids.add(item.id);
  }
  for (const [index,source] of submitted.entries()) {
    const key = keys[index];
    let saved, row = source;
    if (source.id != null) {
      // Only a trusted existing item can bypass pending-call inference.
      saved = originals.get(source.id);
      if (!saved) invalid();
      originals.delete(source.id);
      if (itemReference(source)) {
        if (Object.keys(source).some(k => !['type','id'].includes(k))) invalid();
        row = saved;
      }
      row = {...row};
      delete row.id;
      if (itemReference(source) && !append && row.type === 'custom_tool_call_output') {
        if (row.status !== 'completed') invalid();
        delete row.status;
      }
    } else if (source.call_id == null) {
      inferred.push(index);
    }
    if (!['function_call_output','custom_tool_call_output'].includes(row.type) ||
        (row.call_id !== key && !(row.type === 'function_call_output' && row.call_id == null))) invalid();
    row = {...row,call_id:key};
    checked.push(row);
    // Use the destination's exact projection. Only the conversation view
    // hides the custom status. Validate result content against its call below.
    if (observed || saved) {
      const actual = observed ? observed[index] : saved;
      if (!object(actual) || !applicationId(actual.id) || ids.has(actual.id) ||
          (source.id != null && source.id !== actual.id)) invalid();
      ids.add(actual.id);
      const expected = resultPageItem(row,actual.id,append);
      if (!isDeepStrictEqual(actual,expected) || (saved && !isDeepStrictEqual(saved,expected))) invalid();
    }
  }
  if (originals.size) invalid();
  if (inferred.length) {
    const previous = new Map();
    if (mutable) {
      for (const key of confirmed) {
        const {kind,parent} = bindings.get(key);
        if (kind === 'function_call') previous.set(key,parent == null ? null : {type:'program',caller_id:parent});
      }
    }
    checkPendingTargets(prefix,request,history,checked,inferred,previous,id);
  }
  let index = 0;
  return rows.map(row => row.type === 'mcp_approval_response' ? row : checked[index++]);
}

/** Verify a saved tool-only write locally. Return a private copy in the
 * original submission order, which is part of the server's receipt key. */
export function verifiedResponseToolSubmission(resource, results, submitted, options) {
  return verifyFollowupSubmission(resource, results, submitted, options);
}

export function verifyFollowupSubmission(resource, results, submitted, options, registration) {
  const { request, responseId: id, conversationId, confirmedCallIds = [], mcpDecisions } = options ?? {};
  const invalid = () => { throw new ResponseStreamProtocolError('Tool submission differs from the original calls', id); };
  let body;
  try {
    if (!object(submitted) || !storedToolJson(submitted)) invalid();
    body = conversationId == null ? storedRequest(submitted, id) : structuredClone(submitted);
  } catch { invalid(); }
  let bindings;
  const approvals = new Map();
  if (mcpDecisions == null) {
    bindings = resultBindings(resource, results, options);
  } else {
    if (conversationId != null || ['mcpDecisions', 'mcp_decisions', 'mcpApprovalRequests',
      'mcp_approval_requests'].some(k => Object.hasOwn(body, k))) invalid();
    bindings = new Map();
    const targets = new Map();
    const batch = reviewedDecisions(resource, mcpDecisions, options, bindings, targets);
    checkApprovalTargets(body, batch.mcpApprovalRequests, targets, id, registration);
    for (const item of batch.input) approvals.set(item.approval_request_id, item);
  }
  const outputs = boundResults(resource, results, confirmedCallIds, bindings, id,
    {immutableParent:body.previous_response_id != null, append:conversationId != null,
      partialAppend:options.partialAppend});
  let rows, conversation = conversationId;
  if (conversation != null) {
    rows = body.items;
    if (!keys(body, ['items']) || !Array.isArray(rows) || rows.length > 20) invalid();
  } else {
    rows = body.input;
    if (!Array.isArray(rows) || Object.hasOwn(body, 'items')) invalid();
    if (body.previous_response_id != null) {
      // HTTP receipt lookup cannot use a connection-local WebSocket parent.
      if (body.previous_response_id !== id || body.conversation != null ||
          request.store === false || resource.store === false) invalid();
    } else {
      conversation = resultOwner(body.conversation, id);
    }
  }
  checkResultOwner(request, resource, conversation, id);
  rows = submissionRows(rows, options.submissionTargets, resource, request, options.toolHistory,
    bindings, confirmedCallIds, conversation != null, Object.hasOwn(body,'items'), id, options.promptVersion);
  const pending = new Map(outputs.map(row => [row.call_id, row]));
  for (const row of rows) {
    if (row?.type === 'mcp_approval_response') {
      const key = row.approval_request_id;
      const expected = approvals.get(key);
      if (!expected) invalid();
      if (Object.hasOwn(row, 'request_id')) expected.request_id = key;
      if (Object.hasOwn(row, 'id')) expected.id = null;
      if (!isDeepStrictEqual(row, expected)) invalid();
      approvals.delete(key);
      continue;
    }
    if (!pending.has(row?.call_id) ||
        !submittedResultMatches(row, pending.get(row.call_id), bindings.get(row.call_id), conversationId != null)) invalid();
    pending.delete(row.call_id);
  }
  if (pending.size || approvals.size) invalid();
  return body;
}

function validSequence(value) {
  return Number.isSafeInteger(value) && value >= 0;
}

const cursorPhases = ['created', 'starting', 'queued', 'in_progress', 'projected', 'terminal'];
const hexDigest = value => value.length === 64 && !/[^0-9a-f]/.test(value);

function checkpointMac(key, scope, id, body) {
  if (!(key instanceof Uint8Array) || key.byteLength < 32) {
    throw new TypeError('Expected at least 32 bytes of checkpoint key material');
  }
  if ([scope, id].some(value => !shortText(value, 512) || value.includes('\0'))) {
    throw new TypeError('Expected a checkpoint scope and response ID');
  }
  return createHmac('sha256', key).update(['q4t.responses.cursor.v1', scope, id, body].join('\0')).digest('hex');
}

function checkpointPromptOptions(seen) {
  if (!seen || !Object.keys(seen).length) return [];
  const { tool_choice: choice, parallel_tool_calls: parallel, max_tool_calls: limit, format } = seen;
  // Only the selector digest and observed scalars. An absent limit differs from null.
  return [choice ?? '-', parallel === undefined ? '-' : Number(parallel),
    limit === undefined ? '-' : limit === null ? 'n' : limit, format ?? '-'];
}

function restorePromptOptions(parts, invalid) {
  const [choice, parallel, limit, fmt] = parts;
  if (parts.every(value => value === '-') || (choice !== '-' && !hexDigest(choice)) ||
      !['-', '0', '1'].includes(parallel) ||
      (!['-', 'n'].includes(limit) && (!/^[1-9][0-9]{0,9}$/.test(limit) || Number(limit) > 2147483647)) ||
      !['-', 'text', 'json_object', 'json_schema'].includes(fmt)) throw invalid;
  const seen = {};
  if (choice !== '-') seen.tool_choice = choice;
  if (parallel !== '-') seen.parallel_tool_calls = parallel === '1';
  if (limit !== '-') seen.max_tool_calls = limit === 'n' ? null : Number(limit);
  if (fmt !== '-') seen.format = fmt;
  return Object.freeze(seen);
}

const responseIdentityKeys = ['created_at', 'model', 'previous_response_id', 'conversation'];

const turnVerbosity = ['-', 'low', 'medium', 'high'];
const turnFormat = ['-', 'text', 'json_object', 'json_schema'];

function packTurnCheckpoint(fields, identity) {
  // Two uint32 limits cost 11 characters, one more than the maximum
  // decimal tool limit. Keep all nine digests and the existing authenticator.
  const [,seq,output,phase,prompt,version,fmt,verbosity,pin,choice='-',parallel='-',limit='-',kind='-'] = fields;
  const image = identity.image == null ? '-' : identity.image === 'enabled' ? 'e' : 'd';
  const flags = [cursorPhases.indexOf(phase),output,turnVerbosity.indexOf(verbosity),
    image,parallel,turnFormat.indexOf(kind)].join('');
  let limits = limit;
  if (identity.max_output_tokens != null) {
    const packed = Buffer.alloc(8);
    packed.writeUInt32BE(identity.max_output_tokens);
    packed.writeUInt32BE(limit === '-' ? 0 : limit === 'n' ? 2 ** 31 : Number(limit), 4);
    limits = packed.toString('base64url');
  }
  return [identity.max_output_tokens == null ? 'q4t_rc5' : 'q4t_rc6',
    seq.toString(16),flags,prompt,version,fmt,pin,choice,limits,
    ...responseIdentityKeys.map(k => identity[k] ?? '-'), identity.turns ?? '-'];
}

function unpackTurnCheckpoint(fields, invalid) {
  if (fields.length !== 14 || !/^(?:0|[1-9a-f][0-9a-f]{0,13})$/.test(fields[1]) ||
      !/^[0-5][01][0-3][ed-][01-][0-3]$/.test(fields[2])) throw invalid;
  const [tag,seq,flags,prompt,version,fmt,pin,choice,limits,...digests] = fields;
  let limit = limits, budget;
  if (tag === 'q4t_rc6') {
    const packed = Buffer.from(limits, 'base64url');
    if (packed.length !== 8 || packed.toString('base64url') !== limits) throw invalid;
    budget = packed.readUInt32BE();
    const calls = packed.readUInt32BE(4);
    if (!budget || budget >= 2 ** 31 || calls > 2 ** 31) throw invalid;
    limit = !calls ? '-' : calls === 2 ** 31 ? 'n' : String(calls);
  }
  const [phase,output,verbosity,image,parallel,kind] = flags;
  const options = [choice,parallel,limit,turnFormat[kind]];
  fields.splice(0,fields.length,'q4t_rc3',String(parseInt(seq,16)),output,cursorPhases[phase],
    prompt,version,fmt,turnVerbosity[verbosity],pin);
  if (options.some(v => v !== '-')) fields.push(...options);
  if (image !== '-') {
    fields[0] = 'q4t_rc4';
    fields.push(image);
  }
  const receipt = digests.pop();
  fields.push(...digests);
  if (budget && receipt === '-') return {budget};
  const raw = Buffer.from(receipt,'base64url');
  if (raw.length !== 32 || raw.toString('base64url') !== receipt) throw invalid;
  return {budget, turns:raw.toString('hex')};
}

function compactCheckpoint(fields, identity) {
  if (!Object.keys(identity).length) return fields.join('.');
  // Retain every digest, including explicit nulls, in the existing 512-character limit.
  if (identity.turns || identity.max_output_tokens != null) fields = packTurnCheckpoint(fields,identity);
  else {
    fields[0] = identity.image ? 'q4t_rc4' : 'q4t_rc3';
    if (identity.image) fields.push(identity.image === 'enabled' ? 'e' : 'd');
    fields.push(...responseIdentityKeys.map(key => identity[key] ?? '-'));
  }
  return fields.map(value => value.length === 64
    ? Buffer.from(value, 'hex').toString('base64url') : value).join('.');
}

function expandCheckpoint(fields, invalid) {
  const {turns, budget} = ['q4t_rc5', 'q4t_rc6'].includes(fields[0])
    ? unpackTurnCheckpoint(fields,invalid) : {};
  let image;
  if (fields[0] === 'q4t_rc4') {
    if (![14,18].includes(fields.length) || !['e','d'].includes(fields.at(-5))) throw invalid;
    image = fields.splice(-5,1)[0] === 'e' ? 'enabled' : 'disabled';
  } else if (fields[0] !== 'q4t_rc3') return {};
  if (![13, 17].includes(fields.length)) throw invalid;
  for (const [i, value] of fields.entries()) {
    if (value.length < 43) continue;
    const raw = Buffer.from(value, 'base64url');
    if (raw.length !== 32 || raw.toString('base64url') !== value) throw invalid;
    fields[i] = raw.toString('hex');
  }
  const parts = fields.splice(-4);
  if ((!image && !turns && !budget && parts.every(v => v === '-')) || parts.some(v => v !== '-' && !hexDigest(v))) throw invalid;
  fields[0] = fields.length === 13 ? 'q4t_rc2' : 'q4t_rc1';
  const entries = responseIdentityKeys.map((key, i) => [key, parts[i]]).filter(([, v]) => v !== '-');
  if (budget) entries.push(['max_output_tokens',budget]);
  if (turns) entries.push(['turns',turns]);
  if (image) entries.push(['image',image]);
  return Object.fromEntries(entries);
}

/** The last contiguous position that can be skipped when retrieving this response. */
export class ResponseStreamCursor {
  #responseId;
  #sequenceNumber;
  #sawOutput;
  #progress;
  #canCheckpoint;
  #prompt;
  #text;
  #toolPin;
  #promptTools; // Only values observed on this response.
  #replayCheck;
  #progressIdentity = {};

  constructor(responseId = null, sequenceNumber = null, sawOutput = false) {
    if (responseId !== null && (typeof responseId !== 'string' || !responseId)) {
      throw new TypeError('Expected a nonempty response ID');
    }
    if (sequenceNumber !== null && (responseId === null || !validSequence(sequenceNumber))) {
      throw new TypeError('A saved sequence requires an ID and a nonnegative safe integer');
    }
    if (typeof sawOutput !== 'boolean' || (sawOutput && sequenceNumber === null)) {
      throw new TypeError('An output marker requires a saved event position');
    }
    this.#sawOutput = sawOutput;
    this.#responseId = responseId;
    this.#sequenceNumber = sequenceNumber;
    // A cursor restored from the numeric position has no snapshot history.
    this.#progress = sequenceNumber === null ? null : 'resumed';
    this.#canCheckpoint = sequenceNumber === null;
  }

  get response_id() { return this.#responseId; }
  get sequence_number() { return this.#sequenceNumber; }
  get saw_output() { return this.#sawOutput; }
  get terminal() { return this.#progress === 'terminal'; }
  get _progress() { return this.#progress; }
  get _canCheckpoint() { return this.#canCheckpoint; }
  get _prompt() { return this.#prompt; }
  get _text() { return this.#text; }
  get _toolPin() { return this.#toolPin; }
  get _promptTools() { return this.#promptTools; }
  get _replayCheck() { return this.#replayCheck; }
  get _progressIdentity() { return { ...this.#progressIdentity }; }
  get prompt_version() { return this.#prompt?.version ?? null; }

  _forReplay(observed) {
    // Start before sequence zero without dropping the original local bindings.
    const fresh = new ResponseStreamCursor(this.#responseId);
    fresh.#prompt = this.#prompt;
    fresh.#text = this.#text;
    fresh.#toolPin = this.#toolPin;
    fresh.#promptTools = this.#promptTools;
    fresh.#progressIdentity = this._progressIdentity;
    fresh.#replayCheck = replayCheck(this, observed, fresh.#progressIdentity);
    return fresh;
  }

  checkpoint({ key, scope }) {
    if (!this.#canCheckpoint || !cursorPhases.includes(this.#progress)) {
      throw new TypeError('Expected a verified response checkpoint');
    }
    const prompt = this.#prompt === undefined ? 'u' : this.#prompt?.digest ?? '-';
    const options = checkpointPromptOptions(this.#promptTools);
    const fields = [options.length ? 'q4t_rc2' : 'q4t_rc1', this.#sequenceNumber, Number(this.#sawOutput), this.#progress,
      prompt, this.prompt_version ?? '-', this.#text?.digest ?? '-', this.#text?.verbosity ?? '-',
      this.#toolPin, ...options];
    const body = compactCheckpoint(fields, this.#progressIdentity);
    return body + '.' + checkpointMac(key, scope, this.#responseId, body);
  }

  static fromCheckpoint(token, { key, scope, responseId }) {
    const invalid = new ResponseStreamProtocolError('Invalid response checkpoint', responseId);
    if (typeof token !== 'string' || token.length > 512 || /[^\x00-\x7f]/.test(token)) throw invalid;
    const last = token.lastIndexOf('.');
    const body = token.slice(0, last);
    const tag = token.slice(last + 1);
    const expected = checkpointMac(key, scope, responseId, body);
    if (last < 0 || !hexDigest(tag) || !timingSafeEqual(Buffer.from(tag), Buffer.from(expected))) throw invalid;
    const fields = body.split('.');
    const identity = expandCheckpoint(fields, invalid);
    if (!(fields.length === 9 && fields[0] === 'q4t_rc1') &&
        !(fields.length === 13 && fields[0] === 'q4t_rc2')) throw invalid;
    const [, number, output, phase, prompt, version, fmt, verbosity, pin] = fields;
    const sequence = Number(number);
    if (!validSequence(sequence) || String(sequence) !== number || !['0', '1'].includes(output) ||
        !cursorPhases.includes(phase) || (!['-', 'u'].includes(prompt) && !hexDigest(prompt)) ||
        (version !== '-' && (['-', 'u'].includes(prompt) || !/^[1-9][0-9]{0,8}$/.test(version))) ||
        (fmt !== '-' && !hexDigest(fmt)) || !['-', 'low', 'medium', 'high'].includes(verbosity) ||
        !hexDigest(pin)) throw invalid;
    const cursor = new ResponseStreamCursor(responseId, sequence, output === '1');
    cursor.#canCheckpoint = true;
    cursor.#progress = phase;
    if (prompt !== 'u') {
      cursor.#prompt = prompt === '-' ? null : Object.freeze({ digest: prompt, version: version === '-' ? null : version });
    }
    if (fmt !== '-' || verbosity !== '-') {
      cursor.#text = Object.freeze({ digest: fmt === '-' ? null : fmt, verbosity: verbosity === '-' ? null : verbosity });
    }
    cursor.#toolPin = pin;
    cursor.#progressIdentity = identity;
    if (fields[0] === 'q4t_rc2') cursor.#promptTools = restorePromptOptions(fields.slice(9), invalid);
    return cursor;
  }

  _advance(verified) {
    this._bind(verified.response_id);
    this.#sequenceNumber = verified.sequence_number;
    this.#sawOutput = verified.saw_output;
    this.#progress = verified.#progress;
    this.#prompt = verified.#prompt;
    this.#text = verified.#text;
    this.#toolPin = verified.#toolPin;
    this.#promptTools = verified.#promptTools;
    this.#progressIdentity = verified.#progressIdentity;
  }

  _rememberOutputLimit(id, identity) {
    // A verified GET can establish the limit, but has no SSE position.
    if (this.#responseId === id) bindOutputLimit(this.#progressIdentity, identity, id, false);
  }

  _checkId(id) {
    if (typeof id !== 'string' || !id) {
      throw new ResponseStreamProtocolError('Missing response ID for stream cursor', this.#responseId ?? undefined);
    }
    if (this.#responseId !== null && this.#responseId !== id) {
      throw new ResponseStreamProtocolError('Response ID differs from stream cursor', this.#responseId);
    }
  }

  _bind(id) {
    this._checkId(id);
    this.#responseId = id;
  }

  _record(id, sequence, commit, progress, sawOutput, context, identity) {
    const next = this.#sequenceNumber === null ? 0 : this.#sequenceNumber + 1;
    if (!validSequence(sequence) || sequence !== next) {
      throw new ResponseStreamProtocolError('Unexpected response event sequence', this.#responseId ?? id);
    }
    this._bind(id);
    if (commit) {
      this.#sequenceNumber = sequence;
      this.#sawOutput ||= sawOutput;
      this.#progress = progress;
      this.#prompt = context.prompt;
      this.#text = context.text;
      this.#toolPin = context.toolPolicy.pin;
      this.#promptTools = Object.freeze({ ...context.toolPolicy.promptTools });
      this.#progressIdentity = { ...identity };
    }
  }
}

function checkProgress(kind, resource, rid, previous, sawOutput, sequence) {
  // An ID-only notification can omit fields required on native snapshots.
  const native = Object.hasOwn(resource, 'created_at');
  if (((native || Object.hasOwn(resource, 'object')) && resource.object !== 'response') ||
      ((native || Object.hasOwn(resource, 'output')) && !Array.isArray(resource.output)) ||
      resource.error != null || resource.incomplete_details != null || resource.completed_at != null) {
    throw new ResponseStreamProtocolError('Invalid progress response snapshot', rid);
  }
  if (native || Object.hasOwn(resource, 'status')) {
    const allowed = kind === 'response.created' ? ['queued', 'in_progress'] : [kind.slice(9)];
    if (!allowed.includes(resource.status)) {
      throw new ResponseStreamProtocolError('Progress event and resource status differ', rid);
    }
  }
  if (sawOutput || (kind === 'response.created' && previous !== null) ||
      (kind === 'response.queued' && (![null, 'created', 'resumed'].includes(previous) ||
        (sequence != null && sequence !== 1))) ||
      (kind === 'response.in_progress' && previous === 'in_progress')) {
    throw new ResponseStreamProtocolError('Unexpected response progress transition', rid);
  }
  if (kind === 'response.created') return resource.status === 'in_progress' ? 'starting' : 'created';
  return kind.slice(9);
}

/** Consume the SDK iterator to EOF, preserving its terminal resource and errors. */
export async function readResponseTerminal(events, options = {}) {
  return readTerminal(events, options, false);
}

async function readTerminal(events, { responseId, cursor, retrieveStored, request,
  retrievalInclude, mcpApprovalRequests, toolHistory, legacyQueue, promptVersion, [pollBinding]:poll }, storedStream) {
  if (cursor && responseId != null) cursor._checkId(responseId);
  responseId = cursor?.response_id ?? responseId;
  if (cursor?.terminal) throw new ResponseStreamProtocolError('Event after terminal response', responseId);
  // The original request may rely on instructions or stored history.
  const complete = retrieveStored != null && request?.stream === true &&
    (request.background === true || creationSource(request));
  const context = requestContext(request, responseId, cursor, toolHistory, mcpApprovalRequests, complete, legacyQueue, promptVersion);
  const policy = context.toolPolicy.review;
  // Pending output can switch to a private cursor. Retain the original
  // constraints until the terminal and EOF have both been verified.
  const identity = { ...cursor?._progressIdentity, ...poll?.identity };
  const format = answerFormat(request, responseId, promptVersion);
  const checkpoint = cursor;
  let progress = cursor?._progress ?? null;
  checkQueue(progress, context.operation.background, responseId);
  let sawOutput = cursor?.saw_output ?? false;
  // Only a cursor that skipped output or lacks prefix history can start mid-item.
  const suffix = sawOutput || progress === 'resumed';
  const probabilities = Probabilities.forRequest(request, retrievalInclude, responseId, context.promptScores);
  let lookup;
  if (complete) {
    // requestContext already froze the operation and tool settings.
    lookup = {};
    for (const name of generationSettings) lookup[name] = request[name];
  }
  // A foreground GET can stream the journal of a JSON creation.
  const streaming = storedStream || request?.stream === true;
  const messages = streaming
    ? new Messages(suffix, probabilities, probabilities.include, retrievalInclude) : new ProjectedAnnotations(suffix);
  const speech = new Speech(suffix, context.operation.q4t_audio ?? null, streaming);
  const calls = callsFor(request, suffix, responseId, mcpApprovalRequests, toolHistory,
    retrievalInclude ?? probabilities?.include, promptVersion);
  checkResponseOrigin(responseId, context, responseId, {identity});
  calls.catalog.approvals.checkLocal(responseId);
  // An explicit target guides fallback reads. Only a checked event may
  // publish it to an initially empty cursor.
  // A prompt-only request may still dispatch tools. Full replay needs their
  // events even when ordinary readers allow a projected terminal.
  if (cursor?._replayCheck) calls.plain = false;
  let terminal;
  let terminalSequence;
  for await (const event of events) {
    const kind = event?.type;
    if (kind === 'error') throw new ResponseStreamError(event, responseId);
    if (terminal) {
      throw new ResponseStreamProtocolError('Event after terminal response', responseId);
    }
    if (typeof kind !== 'string' || !kind) {
      throw new ResponseStreamProtocolError('Missing response event type', responseId);
    }
    if (!kind.startsWith('response.')) {
      throw new ResponseStreamProtocolError('Unexpected response event type', responseId);
    }
    const numbered = Object.hasOwn(event, 'sequence_number');
    // A private cursor enforces the same ordering without publishing a checkpoint.
    if (progress === null && numbered && !cursor) cursor = new ResponseStreamCursor();
    if (progress === null && cursor && kind !== 'response.created' && !terminals.has(kind) &&
        (responseId == null || snapshots.has(kind))) {
      throw new ResponseStreamProtocolError('Missing initial response.created', responseId);
    }
    const lifecycle = terminals.has(kind) || snapshots.has(kind);
    const resource = lifecycle ? event.response : undefined;
    if (lifecycle) {
      if (typeof resource?.id !== 'string' || !resource.id) {
        throw new ResponseStreamProtocolError('Response event has no resource ID', responseId);
      }
      if (responseId != null && resource.id !== responseId) {
        throw new ResponseStreamProtocolError('Response ID changed in stream', responseId);
      }
      checkResponseOrigin(resource.id, context, responseId,
        {resource, origins:calls.catalog.origins, snapshot:snapshots.has(kind)});
    }
    let pending = false;
    // Retain explicit phases even in projected streams without a request.
    if (['response.output_item.added', 'response.output_item.done', 'response.compaction.compacting'].includes(kind)) {
      if (messages.rememberOutput(event.output_index, event.item, responseId, event, calls.projection)) pending = true;
    } else if (snapshots.has(kind) && Array.isArray(event.response?.output)) {
      for (const [index, item] of event.response.output.entries()) {
        if (messages.rememberPhase(index, item, event.response.id)) pending = true;
      }
    }
    if (calls?.accept(kind, event, responseId)) pending = true;
    if (messages?.accept(kind, event, responseId)) pending = true;
    speech.accept(kind, event, responseId);
    if (speech.requested || speech.phase) {
      pending ||= kind.startsWith('response.audio.') ||
        ['response.output_text.done', 'response.refusal.done'].includes(kind);
    }
    if (pending && cursor && cursor === checkpoint) {
      // Keep unverified output replayable after disconnect.
      cursor = new ResponseStreamCursor(cursor.response_id, cursor.sequence_number, cursor.saw_output);
    }
    if (kind.endsWith('.delta') || kind.startsWith('response.output_item.') || event.output_index != null) {
      sawOutput = true;
    }
    if (lifecycle) {
      responseId = resource.id;
      if (!cursor && Object.hasOwn(resource, 'created_at')) {
        throw new ResponseStreamProtocolError('Missing response event sequence', responseId);
      }
      if (snapshots.has(kind)) {
        progress = checkProgress(kind, resource, responseId, progress, sawOutput, event.sequence_number);
        checkQueue(progress, context.operation.background, responseId);
        checkContext(resource, responseId, context, true);
        checkUsage(resource, responseId);
        bindResponseIdentity(identity, resource, responseId, true);
        if (Object.hasOwn(resource, 'top_logprobs')) probabilities?.checkTop(resource, responseId);
      }
      if (terminals.has(kind)) {
        if (resource.status !== terminals.get(kind)) {
          throw new ResponseStreamProtocolError('Terminal event and resource status differ', responseId);
        }
        // _record binds the ID even before EOF confirms the terminal.
        checkOperation(resource, context.operation, responseId);
        checkToolPolicy(resource, responseId, context.toolPolicy);
        checkNativeDefaults(resource, context.nativeDefaults, responseId);
        checkUsage(resource, responseId);
        bindOutputLimit(identity, resource, responseId, !Object.hasOwn(resource, 'object'),
          context.generation?.max_output_tokens);
        if (context.promptScores) {
          matchPrompt(context.prompt, promptSignature(resource.prompt, responseId, true), responseId);
          checkPromptTop(resource, context.promptScores, responseId);
        }
        terminal = resource;
        terminalSequence = event.sequence_number;
      } else if (resource.output?.length || resource.q4t_audio != null || resource.output_text) {
        sawOutput = true;
      }
    }
    if (numbered !== !!cursor) {
      throw new ResponseStreamProtocolError('Inconsistent response event numbering', responseId);
    }
    progress ??= 'projected';
    if (cursor) cursor._record(responseId, event.sequence_number, !terminal, progress, sawOutput, context, identity);
    // Pending output may switch to a private cursor before the terminal.
    checkpoint?._replayCheck?.(event.sequence_number, kind, progress, sawOutput, terminal);
  }
  const checks = { policy, sawOutput, speech, calls, messages, context, format, probabilities };
  if (!terminal) {
    if (retrieveStored == null || typeof responseId !== 'string' || !responseId) {
      throw new ResponseStreamProtocolError('Stream ended before a terminal response', responseId);
    }
    const resource = await checkedRecoveryReply(retrieveStored(responseId), responseId);
    bindResponseIdentity(identity, resource, responseId);
    if (lookup) checkRecoveryBinding(resource, lookup, responseId, context);
    const verified = verifyTerminal(resource, responseId, { ...checks, stored: true });
    checkpoint?._rememberOutputLimit(responseId, identity);
    return verified;
  }
  // A broken connection or rejected receipt must leave the terminal replayable.
  // An untagged notification may omit fields but cannot authorize a call.
  bindResponseIdentity(identity, terminal, responseId, !Object.hasOwn(terminal, 'object'));
  verifyTerminal(terminal, responseId, { ...checks, stored: false });
  if (cursor) cursor._record(responseId, terminalSequence, true, 'terminal', false, context, identity);
  if (checkpoint && cursor !== checkpoint) checkpoint._advance(cursor);
  return terminal;
}

const pendingReceipts = new WeakMap();
const pollBinding = Symbol('pollBinding');
const pollDigests = [...responseIdentityKeys, 'turns'];

function pollPin(checks) {
  // The Python rp1 encoder mirrors sortedKeys and JSON.stringify, including
  // index properties, UTF-16 key order and number spelling. Keep SSE pins stable.
  return toolPin(checks.request, checks.responseId, checks.toolHistory, checks.mcpApprovalRequests,
    [checks.legacyQueue, checks.promptVersion]);
}

function verifiedPending(notice) {
  const receipt = pendingReceipts.get(notice);
  if (!receipt || notice.response_id !== receipt.id || notice.status !== receipt.status) {
    throw new TypeError('Expected a verified pending Response');
  }
  return receipt;
}

/** A pending JSON lookup. Pass this verified notice to the next SDK operation. */
export class ResponsePending extends Error {
  constructor(responseId, status) {
    super('Stored response is ' + status);
    this.name = 'ResponsePending';
    this.response_id = responseId;
    this.status = status;
  }

  checkpoint({key, scope}) {
    const {id, status, selectors, pin, identity} = verifiedPending(this);
    const image = {enabled:'e', disabled:'d'}[identity.image] ?? '-';
    const flags = (status === 'queued' ? 'q' : 'i') + selectors + image;
    const body = ['q4t_rp1', flags, pin, identity.max_output_tokens ?? '-',
      ...pollDigests.map(k => identity[k] ?? '-')].join('.');
    return body + '.' + checkpointMac(key, scope, id, body);
  }

  static fromCheckpoint(token, {responseId, key, scope}) {
    requireStoredId(responseId);
    const invalid = new TypeError('Invalid pending Response checkpoint');
    if (typeof token !== 'string' || token.length > 512) throw invalid;
    const last = token.lastIndexOf('.');
    const body = token.slice(0,last), tag = token.slice(last + 1);
    const expected = checkpointMac(key, scope, responseId, body);
    if (last < 0 || !hexDigest(tag) || !timingSafeEqual(Buffer.from(tag), Buffer.from(expected))) throw invalid;
    const [version, flags, pin, limit, ...digests] = body.split('.');
    if (version !== 'q4t_rp1' || digests.length !== pollDigests.length ||
        !/^[qi][01]{2}[ed-]$/.test(flags) || !hexDigest(pin) ||
        digests.some(v => v !== '-' && !hexDigest(v)) ||
        (limit !== '-' && (!/^[1-9][0-9]{0,9}$/.test(limit) || Number(limit) >= 2**31))) throw invalid;
    const identity = {};
    for (const [i,v] of digests.entries()) if (v !== '-') identity[pollDigests[i]] = v;
    if (limit !== '-') identity.max_output_tokens = Number(limit);
    if (flags[3] !== '-') identity.image = flags[3] === 'e' ? 'enabled' : 'disabled';
    const status = flags[0] === 'q' ? 'queued' : 'in_progress';
    const notice = new ResponsePending(responseId, status);
    pendingReceipts.set(notice, {id:responseId, status, selectors:flags.slice(1,3), pin, identity});
    return notice;
  }
}

function bindPoll(checks, beta = false, multiAgent, pending, cursor) {
  const {responseId:id} = checks;
  if (typeof beta !== 'boolean' || typeof multiAgent !== 'boolean') {
    throw new ResponseStreamProtocolError('Invalid stored response selectors', id);
  }
  const selectors = String(Number(beta)) + Number(multiAgent);
  if (pending == null) {
    checks[pollBinding] = {selectors, identity:{}};
    return;
  }
  const invalid = new ResponseStreamProtocolError('Pending receipt differs from original operation', id);
  let prior;
  try { prior = verifiedPending(pending); } catch { throw invalid; }
  const {identity, status} = prior;
  if (id !== prior.id || selectors !== prior.selectors || pollPin(checks) !== prior.pin ||
      Object.entries(cursor?._progressIdentity ?? {}).some(([k,v]) => Object.hasOwn(identity,k) && identity[k] !== v)) {
    throw invalid;
  }
  // Never advance a JSON notice while checking the next operation.
  checks[pollBinding] = {selectors, identity:{...identity}, previous:status};
}

function checkRecoveryBinding(resource, original, responseId, context, legacyQueue) {
  // The application may have no ID until this lookup. Check even the snapshots
  // that yield a pending ID, without relying on object member order.
  checkOperation(resource, context?.operation ?? operationSettings(original, responseId, true), responseId, true);
  if (!context) checkNativeDefaults(resource, nativeDefaults(original, responseId, legacyQueue), responseId);
  checkToolSettings(resource, responseId, context?.toolPolicy ?? toolSettings(original, responseId, true));
  checkGenerationSettings(resource, original, responseId);
}

async function* recoveryEvents(events, original, responseId, legacyQueue) {
  for await (const event of events) {
    if (snapshots.has(event?.type) || terminals.has(event?.type)) {
      // A rejected terminal must not advance a resumable cursor.
      if (typeof event.response?.id !== 'string' || !/^resp_[A-Za-z0-9_-]{1,123}$/.test(event.response.id) ||
          (terminals.has(event.type) && event.response.object !== 'response')) {
        throw new ResponseStreamProtocolError('Invalid stored Response identity', responseId);
      }
      checkQueue(event.type.slice(9), original.background === true, responseId);
      checkRecoveryBinding(event.response, original, responseId, undefined, legacyQueue);
    }
    yield event;
  }
}

function storedRequest(request, responseId) {
  if (!request || typeof request !== 'object' || Array.isArray(request) ||
      (request.store != null && request.store !== true) ||
      (request.stream != null && typeof request.stream !== 'boolean') ||
      [...localHistoryKeys, 'beta', 'betas', 'q4t_replay_only', 'extra_body', 'extra_headers', 'extra_query']
        .some(k => Object.hasOwn(request, k))) {
    throw new ResponseStreamProtocolError('Expected the original stored JSON body', responseId);
  }
  createControls(request, responseId, true);
  operationText(request, responseId, true);
  imageSelection(request, responseId, true, null);
  inferenceSettings(request, responseId);
  toolSettings(request, responseId, true);
  return structuredClone(request);
}

function localResponseCalls({request, responseId, toolHistory, mcpApprovalRequests, promptVersion, retrievalInclude}) {
  // requestContext checks effective options for registered prompts.
  if (promptVersion == null) scoreOptions(request, responseId);
  answerFormat(request, responseId, promptVersion);
  reviewPolicy(request, responseId);
  const calls = callsFor(request, false, responseId, mcpApprovalRequests, toolHistory, retrievalInclude, promptVersion);
  calls.catalog.approvals.checkLocal(responseId);
  return calls;
}

function recoveredResource(resource, checks) {
  const {request:original, responseId, legacyQueue, promptVersion} = checks;
  const id = resource?.id;
  if (typeof id !== 'string' || !/^resp_[A-Za-z0-9_-]{1,123}$/.test(id) ||
      (responseId != null && id !== responseId) || resource.object !== 'response') {
    throw new ResponseStreamProtocolError('Invalid stored Response identity', responseId);
  }
  if (id === original.previous_response_id) {
    throw new ResponseStreamProtocolError('Stored response reuses its previous response ID', responseId);
  }
  checkRecoveryBinding(resource, original, responseId, undefined, legacyQueue);
  const pending = resource.status === 'queued' || resource.status === 'in_progress';
  const poll = checks[pollBinding];
  if (poll.previous === 'in_progress' && resource.status === 'queued') {
    throw new ResponseStreamProtocolError('Pending response returned to queue', responseId);
  }
  if (pending || poll.previous) bindResponseIdentity(poll.identity, resource, responseId, pending);
  let context;
  if (pending || promptVersion != null) {
    context = requestContext(original, responseId, undefined, checks.toolHistory, checks.mcpApprovalRequests,
      false, legacyQueue, promptVersion);
    if (!pending) {
      matchPrompt(context.prompt, promptSignature(resource.prompt, responseId, true), responseId);
      checkPromptTop(resource, context.promptScores, responseId);
    }
  }
  if (pending) {
    checkProgress('response.created', resource, responseId, null, false, null);
    // Do not expose an ID first seen in a lookup until the ledger agrees.
    const calls = localResponseCalls(checks);
    if (calls.catalog.origins?.has(id)) {
      throw new ResponseStreamProtocolError('Pending response reuses an earlier response ID', responseId);
    }
    checkContext(resource, responseId, context, false, calls.catalog.priorOwners);
    checkUsage(resource, responseId);
    calls.catalog.checkResultSources(resource, responseId, calls.projection);
    calls.restrictPrompt(resource, context.toolPolicy, responseId);
    calls.verify(resource, responseId, true);
    const notice = new ResponsePending(id, resource.status);
    pendingReceipts.set(notice, {id, status:resource.status, selectors:poll.selectors,
      pin:pollPin(checks), identity:poll.identity});
    throw notice;
  }
  return resource;
}

// Fetch can follow a Location even with zero SDK retries. Global fetch
// options also override the SDK's serialized body and request headers.
function recoveryOptions(client, signal, responseId) {
  const defaults = client.fetchOptions ?? {};
  if (['method', 'headers', 'body', 'signal'].some(key => Object.hasOwn(defaults, key))) {
    throw new ResponseStreamProtocolError('Unexpected SDK fetch override', responseId);
  }
  const options = { maxRetries: 0, signal, fetchOptions: { redirect: 'error' } };
  // The SDK can replay a 401 independently of maxRetries. Consume that
  // allowance on this request without changing the caller's client.
  if (client._workloadIdentityAuth != null)
    options.__metadata = { workloadIdentityTokenRefreshed: true };
  return options;
}

// Application envelope limit, independent of the embedded tool/schema budget.
const recoveryEventBytes = 96 << 20;

function nativeDouble(n, invalid) {
  // to_chars rounds exact halfway cases to even. JS rounds up. With
  // k fractional places, multiplying by 2^k exposes the half because
  // the remaining factor (5^k) is odd.
  const sign = n < 0 ? '-' : '';
  n = Math.abs(n);
  const [mantissa, exponent] = n.toExponential(16).split('e');
  const k = 16 - Number(exponent);
  let digits = mantissa.replace('.', '');
  if (k >= 0 && n * 2 ** k % 1 === 0.5 && Number(digits.at(-1)) % 2) {
    digits = String(BigInt(digits) - 1n);
  }
  return new DecimalToken(sign + digits + 'e' + (-k), invalid);
}

const decimalValue = value => Number((value.sign < 0 ? '-' : '') + (value.digits || '0') + 'e' + value.power);

function inspectWireNumbers(root, invalid, lossy) {
  let numbers = false;
  function inspect(value) {
    if (value instanceof DecimalToken) {
      const number = decimalValue(value);
      if (!Number.isFinite(number) || value.compare(new DecimalToken(String(number), invalid))) invalid();
    } else if (typeof value === 'number') {
      numbers = true;
    } else if (value && typeof value === 'object') {
      if (lossy?.has(value)) invalid();
      for (const child of Object.values(value)) inspect(child);
    }
  }
  inspect(root);
  return numbers;
}

function checkWireNumbers(response, event, invalid, lossy, writeReceipt = false) {
  // Check declarations, search arguments, attributes and MCP errors before
  // SDK conversion. Scores, logprobs and result strings keep their own rules.
  let numbers = false;
  function inspect(value) {
    if (inspectWireNumbers(value, invalid, lossy)) numbers = true;
  }
  function field(row, key) {
    // A client search can take a scalar root. Its loss is recorded against
    // the parent, possibly alongside unrelated fields such as scores.
    if (lossy?.get(row)?.has(key)) invalid();
    inspect(row?.[key]);
  }
  function annotation(ref) {
    if (['file_citation', 'file_path'].includes(ref?.type)) count(ref, 'index');
    if (['url_citation', 'container_file_citation'].includes(ref?.type)) {
      count(ref, 'start_index');
      count(ref, 'end_index');
    }
  }
  function score(row) {
    const token = row?.logprob;
    const n = token instanceof DecimalToken ? decimalValue(token) : token;
    // A finite, nonzero double may be rounded. A nonzero token must
    // never collapse to zero, including when its original sign was positive.
    const raw = lossy?.get(row)?.get('logprob');
    const chat = writeReceipt && response?.object === 'chat.completion';
    if (!Number.isFinite(n) || n > 0 || (chat && raw?.length > 16384)) invalid();
    if (n === 0 && (token instanceof DecimalToken ? token.sign !== 0 :
      raw && !(chat && zeroExponent.test(raw)))) invalid();
    numbers = true;
    if (row.bytes == null) return;
    if (!Array.isArray(row.bytes)) invalid();
    for (let i = 0; i < row.bytes.length; ++i) count(row.bytes, String(i), 0, 255);
  }
  function probabilities(source) {
    if (!Array.isArray(source.logprobs)) return;
    for (const row of source.logprobs) {
      score(row);
      if (Array.isArray(row.top_logprobs)) row.top_logprobs.forEach(score);
    }
  }
  function part(value) {
    if (value?.type !== 'output_text') return;
    probabilities(value);
    if (Array.isArray(value.annotations)) value.annotations.forEach(annotation);
  }
  function positions(kind) {
    if (kind === 'response.output_text.annotation.added') {
      count(event, 'content_index');
      count(event, 'annotation_index');
      annotation(event.annotation);
    } else if (kind === 'response.content_part.added' || kind === 'response.content_part.done') {
      count(event, 'content_index');
      part(event.part);
    } else if (kind === 'response.reasoning_summary_part.added' || kind === 'response.reasoning_summary_part.done') {
      count(event, 'summary_index');
    } else if (textEvents.has(kind)) {
      if (textEvents.get(kind)[1] === 'output_text') probabilities(event);
      count(event, textEvents.get(kind)[1] === 'summary_text' ? 'summary_index' : 'content_index');
    } else if (['shell_call', 'shell_call_output'].includes(hostedEvents.get(kind)?.[0])) {
      count(event, 'command_index');
    } else if (!['response.output_item.added', 'response.output_item.done'].includes(kind) &&
               !argEvents.has(kind) && !hostedEvents.has(kind)) return;
    count(event, 'output_index');
  }
  function auditPart(value) {
    // Historical positions and bytes need only be lossless here.
    // The matcher checks the resulting projection against the original.
    if (value?.type !== 'output_text') return;
    inspect(value.annotations);
    function token(row) {
      if (!row || typeof row !== 'object') invalid();
      field(row, 'bytes');
      real('logprob', Infinity, row, -Infinity);
    }
    if (Array.isArray(value.logprobs)) {
      for (const row of value.logprobs) {
        token(row);
        if (Array.isArray(row.top_logprobs)) row.top_logprobs.forEach(token);
      }
    }
  }
  function declaration(row, audit = false) {
    // A keyed append can reproduce legacy scores and positions. The
    // receipt matcher still checks the original message and projection.
    if (row?.type === 'message' && Array.isArray(row.content)) row.content.forEach(audit ? auditPart : part);
    if (['additional_tools','tool_search_output','mcp_list_tools'].includes(row?.type)) field(row, 'tools');
    if (row?.type === 'mcp_call') field(row, 'error');
    if (row?.type === 'tool_search_call') field(row, 'arguments');
    if (writeReceipt && row?.type === 'computer_call') {
      // Check both scalar coordinates and nested drag paths before matching.
      field(row, 'action');
      field(row, 'actions');
    }
  }
  function results(row) {
    declaration(row);
    if (row?.type === 'file_search_call' && Array.isArray(row.results)) {
      for (const result of row.results) {
        field(result, 'attributes');
        if (result && Object.hasOwn(result, 'score')) real('score', 1, result);
      }
    }
  }
  function count(row, key, lower = 0, upper = Number.MAX_SAFE_INTEGER) {
    if (!row || !Object.hasOwn(row, key)) return;
    if (writeReceipt && response?.object === 'chat.completion' && lower === 0) {
      const raw = lossy?.get(row)?.get(key);
      if (raw && raw.length <= 16384 && chatNumberToken(raw) === '0') return;
    }
    field(row, key);
    const token = row[key];
    const n = token instanceof DecimalToken ? decimalValue(token) : token;
    if (!Number.isSafeInteger(n) || n < lower || n > upper) invalid();
  }
  function real(key, upper = Infinity, row = response, lower = 0) {
    const value = row[key];
    if (value == null && row === response) return;
    // OutputJson can emit the original token or max_digits10. Keep this
    // exception local to floating fields. Counts and schemas stay exact.
    const raw = lossy?.get(row)?.get(key);
    const exact = value instanceof DecimalToken ? value : raw && new DecimalToken(raw, invalid);
    const n = value instanceof DecimalToken ? decimalValue(value) : value;
    if (!Number.isFinite(n) || n < lower || n > upper) invalid();
    numbers = true;
    if (exact && exact.compare(new DecimalToken(String(n), invalid)) &&
        exact.compare(nativeDouble(n, invalid))) invalid();
  }
  // Progress snapshots can omit both object and output.
  if (response && !writeReceipt) {
    for (const key of ['background', 'store']) {
      if (Object.hasOwn(response, key) && typeof response[key] !== 'boolean') invalid();
    }
    for (const key of operationTextFields) {
      if (Object.hasOwn(response, key) && !validOperationText(key, response[key])) invalid();
    }
    if (response.max_output_tokens != null) count(response, 'max_output_tokens', 1, 2147483647);
    if (response.top_logprobs != null) count(response, 'top_logprobs', 0, 20);
    real('temperature', 2);
    real('top_p', 1);
    real('created_at');
    real('completed_at');
    field(response, 'tool_usage');
    const usage = response.usage;
    for (const key of ['input_tokens', 'output_tokens', 'total_tokens']) count(usage, key);
    for (const key of ['cached_tokens', 'cache_write_tokens']) count(usage?.input_tokens_details, key);
    count(usage?.output_tokens_details, 'reasoning_tokens');
    const cost = response.q4t_moderation_usage;
    for (const key of ['input_tokens', 'output_tokens', 'total_tokens']) count(cost, key);
    count(cost, 'model_steps', 0, 2);
  }
  // Chat metadata receipts contain the full reply. Check original digits
  // before using the SDK projection, including on runtimes without source.
  if (writeReceipt && response?.object === 'chat.completion' && Array.isArray(response.choices)) {
    const counts = (row, keys) => {
      for (const key of keys) count(row, key);
    };
    count(response, 'created');
    counts(response.q4t_moderation_usage, ['input_tokens','output_tokens','model_steps']);
    const usage = response.usage;
    counts(usage, ['prompt_tokens','completion_tokens','total_tokens']);
    counts(usage?.prompt_tokens_details, ['cached_tokens','audio_tokens','text_tokens','image_tokens','cache_write_tokens']);
    counts(usage?.completion_tokens_details,
      ['reasoning_tokens','audio_tokens','text_tokens','accepted_prediction_tokens','rejected_prediction_tokens']);
    counts(usage?.q4t_thinking_budget, ['limit','consumed','forced_closure_tokens']);
    counts(usage?.q4t_audio_preparation, ['input_tokens','output_tokens','audio_tokens']);
    counts(usage?.q4t_audio_synthesis, ['input_tokens','output_tokens']);
    for (const choice of response.choices) {
      count(choice, 'index');
      count(choice?.message?.audio, 'expires_at');
      for (const entries of [choice?.logprobs?.content, choice?.logprobs?.refusal]) {
        probabilities({ logprobs: entries });
      }
      const refs = choice?.message?.annotations;
      if (!Array.isArray(refs)) continue;
      for (const ref of refs) {
        counts(ref?.url_citation, ['start_index','end_index']);
      }
    }
  }
  field(response?.text?.format, 'schema');
  field(response, 'max_tool_calls');
  if (!writeReceipt) field(response, 'multi_agent');
  if (Array.isArray(response?.tools)) inspect(response.tools);
  if (Array.isArray(response?.output)) response.output.forEach(results);
  if (Array.isArray(response?.data)) {
    const audit = writeReceipt && response.object === 'list';
    response.data.forEach(row => declaration(row, audit));
  }
  if (event) {
    positions(event.type);
    results(event.item);
  }
  return numbers;
}

const recoveryDone = Symbol('recovery end marker');

function streamDiagnostic(value) {
  return typeof value?.message === 'string' &&
    ['code', 'param'].every(k => value[k] == null || typeof value[k] === 'string');
}

function checkEventRecord(record, id, position) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid recovery event', id); };
  let text, name;
  try { text = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(record); }
  catch { invalid(); }
  const data = [];
  for (const [line] of text.matchAll(/[^\n]+/g)) {
    if (line.startsWith('\uFEFF')) invalid();
    const colon = line.indexOf(':');
    const field = colon < 0 ? line : line.slice(0, colon);
    const value = colon < 0 ? '' : line.slice(colon + 1).replace(/^ /, '');
    if (field === 'data') data.push(value);
    else if (field === 'event') {
      if (name !== undefined) invalid();
      name = value;
    }
  }
  if (!data.length) {
    if (name !== undefined) invalid();
    return null;
  }
  const payload = data.join('\n');
  if (payload === '[DONE]') {
    if (name && name !== 'message') invalid();
    return recoveryDone;
  } else {
    const obj = receiptJson(payload, id, 'recovery event', object, true, recoveryEventBytes);
    checkWireNumbers(obj.response, obj, invalid);
    // The SDK handles nested errors even without a named SSE event.
    if (obj.error != null) {
      if ((name && name !== 'message' && name !== 'error') || !streamDiagnostic(obj.error) ||
          ['type', 'message', 'code', 'param'].some(k => Object.hasOwn(obj, k))) invalid();
    } else if (name && name !== 'message' && name !== obj.type) invalid();
    const n = obj.sequence_number;
    if (Object.hasOwn(obj, 'sequence_number') && (!(n instanceof DecimalToken) ||
        n.sign < 0 || n.power < 0 || n.compare(new DecimalToken('9007199254740991', invalid)) > 0)) invalid();
    // Check the diagnostic before an SDK can throw its own APIError or
    // coerce the message. Subscriber faults can repeat the last position.
    const sequence = n === undefined ? undefined : n.sign ? Number(n.digits + 'e' + n.power) : 0;
    if (obj.type === 'error') {
      if (!streamDiagnostic(obj) || sequence === undefined ||
          (sequence !== position.last && sequence !== position.last + 1)) invalid();
    } else if (sequence !== undefined) position.last = sequence;
  }
  // Some SDK versions strip a BOM again at the start of each line.
  // Forward only the event name and the exact data that we checked.
  const header = name === undefined ? '' : 'event: ' + name + '\n';
  return Buffer.from(header + 'data: ' + data.join('\ndata: ') + '\n\n');
}

// A failed event must not erase a valid prefix in the same network chunk.
// Yield one record per pull without cloning or buffering the rest of the body.
function checkedEventBody(body, id, transport, after) {
  const reader = body.getReader();
  const position = {last: after ?? -1};
  async function* records() {
    let buffer = Buffer.alloc(4096), size = 0, afterCR = false, first = true, ended = false;
    for (;;) {
      const {value, done} = await reader.read();
      if (done) break;
      for (const byte of value) {
        const skip = afterCR && byte === 10;
        afterCR = byte === 13;
        if (skip) continue;
        const newline = afterCR || byte === 10;
        if (size === recoveryEventBytes)
          throw new ResponseStreamProtocolError('Oversized recovery event', id);
        if (size === buffer.length) {
          const next = Buffer.alloc(Math.min(recoveryEventBytes, size * 2));
          buffer.copy(next);
          buffer = next;
        }
        if (newline && first) {
          first = false;
          if (size >= 3 && buffer[0] === 239 && buffer[1] === 187 && buffer[2] === 191) {
            buffer.copyWithin(0, 3, size);
            size -= 3;
          }
        }
        if (newline && !size) continue;
        const complete = newline && buffer[size-1] === 10;
        buffer[size++] = newline ? 10 : byte;
        if (complete) {
          const record = buffer.subarray(0, size);
          size = 0;
          const checked = checkEventRecord(record, id, position);
          if (checked === null) continue;
          if (ended) throw new ResponseStreamProtocolError('Event after SSE end marker', id);
          // Keep the optional marker out of the SDK. It may stop consuming
          // immediately, before later errors or a transport failure surface.
          if (checked === recoveryDone) ended = true;
          else yield checked;
        }
      }
    }
    // Complete comments or retry lines need no dispatch at EOF.
    if (size && (buffer[size-1] !== 10 || checkEventRecord(buffer.subarray(0, size), id, position) !== null))
      throw new ResponseStreamProtocolError('Incomplete recovery event', id);
  }
  const iterator = records();
  return new ReadableStream({
    async pull(controller) {
      try {
        const {value, done} = await iterator.next();
        if (done) {
          reader.releaseLock();
          controller.close();
          transport.eof = true;
        } else controller.enqueue(value);
      } catch (error) {
        transport.error = error;
        controller.error(error);
        await reader.cancel(error).catch(() => {});
        reader.releaseLock();
      }
    },
    async cancel(reason) {
      transport.cancelled = true;
      await reader.cancel(reason).catch(() => {});
      await iterator.return();
      reader.releaseLock();
    },
  }, {highWaterMark:0});
}

// Some SDKs turn a Fetch AbortError into normal iterator completion. Check
// the source before readResponseTerminal can publish a terminal cursor.
async function* throughEof(events, transport, signal, responseId) {
  yield* events;
  signal?.throwIfAborted();
  if (Object.hasOwn(transport, 'error')) throw transport.error;
  if (!transport.eof || transport.cancelled)
    throw new ResponseStreamProtocolError('Incomplete recovery transport', responseId);
}

const webDimensions = ['image_width', 'image_height', 'thumbnail_width', 'thumbnail_height'];

// A fractional dimension may already be an integer after JSON.parse.
// Only inspect actual result rows. Tool payloads can reuse the same keys.
function checkWebDimensions(data, tokens, invalid) {
  if (!Array.isArray(data.data)) return;
  const reject = () => { throw invalid; };
  for (const item of data.data) {
    if (item?.type !== 'web_search_call' || !Array.isArray(item.results)) continue;
    for (const image of item.results) {
      for (const [key, source] of tokens.get(image) ?? []) {
        const value = image[key];
        if (!source || !Number.isInteger(value)) reject();
        const exact = new DecimalToken(source, reject);
        if (exact.compare(new DecimalToken(BigInt(value).toString(), reject)) ||
            exact.compare(new DecimalToken(String(value), reject))) reject();
      }
    }
  }
}

// A generated APIPromise exposes the original Fetch response before the
// SDK decorates its parsed object. Keep that object and its request ID.
async function checkedRecoveryReply(request, responseId, consume = null,
                                    {compact = false, signal, writeReceipt = false, after} = {}) {
  // Custom adapters returning only objects retain field checks, but cannot
  // supply transport evidence. Official SDKs expose asResponse().
  if (typeof request?.asResponse !== 'function') return consume ? consume(await request) : request;
  const wire = await request.asResponse();
  const invalid = new ResponseStreamProtocolError('Invalid recovery HTTP response', responseId);
  const expected = consume ? 'text/event-stream' : 'application/json';
  const h = wire.headers, media = h.get('content-type') ?? '';
  const length = h.get('content-length'), transfer = h.get('transfer-encoding');
  const codings = (h.get('content-encoding') ?? 'identity').toLowerCase().split(',').map(x => x.trim());
  try {
    if (wire.status !== 200 || h.has('content-range') || media.includes(',') ||
        media.split(';')[0].trim().toLowerCase() !== expected ||
        (transfer !== null && (length !== null || transfer.trim().toLowerCase() !== 'chunked')) ||
        codings.some(k => !['gzip','x-gzip','br','deflate','zstd','identity'].includes(k)) ||
        (length !== null && (!/^[0-9]+$/.test(length) || !/[1-9]/.test(length)))) throw invalid;
    if (consume) {
      if (!request.responsePromise?.then || !wire.body) throw invalid;
      const transport = {};
      const response = new Response(checkedEventBody(wire.body, responseId, transport, after),
        {headers:h, status:wire.status});
      try {
        request.responsePromise = request.responsePromise.then(props => ({...props, response}));
        return await consume(throughEof(await request, transport, signal, responseId));
      } finally {
        // Request context or schema validation can fail before the first
        // iteration, while the SDK does not yet own a reader to close.
        if (!response.body.locked) await response.body.cancel().catch(() => {});
      }
    }
    const bytes = await wire.clone().arrayBuffer();
    if (length !== null && codings.every(k => k === 'identity') &&
        length.replace(/^0+/, '') !== String(bytes.byteLength)) throw invalid;
    // Every colon outside JSON strings contributes one property before
    // decoding. Any fewer properties afterwards means duplicate names.
    let fields = 0, quoted = false, source, data;
    const dimensions = new WeakMap(), lossy = new WeakMap();
    let missingSource = false;
    try {
      source = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(bytes);
      data = JSON.parse(source, function (key, value, context) {
        if (!compact && typeof value === 'number' && context?.source !== String(value)) {
          if (!context?.source) missingSource = true;
          else {
            // Decide after the enclosing declaration or result is known.
            const mark = () => markWireNumber(lossy, this, key, context.source);
            if (!Number.isFinite(value) || (writeReceipt && context.source.length > 16384) ||
                new DecimalToken(context.source, mark).compare(
                new DecimalToken(String(value), mark))) mark();
          }
        }
        if (!compact && typeof value === 'number' && webDimensions.includes(key)) {
          if (!dimensions.has(this)) dimensions.set(this, []);
          dimensions.get(this).push([key, context?.source]);
        }
        // JSON escapes can introduce unpaired surrogates even in valid UTF-8.
        if (compact && (/[\ud800-\udfff]/u.test(key) ||
            (typeof value === 'string' && /[\ud800-\udfff]/u.test(value)))) throw invalid;
        if (value !== null && typeof value === 'object' && !Array.isArray(value))
          fields += Object.keys(value).length;
        return value;
      });
    } catch {
      throw invalid;
    }
    for (let i = 0; i < source.length; ++i) {
      if (quoted && source[i] === '\\') ++i;
      else if (source[i] === '"') quoted = !quoted;
      else if (!quoted && source[i] === ':') --fields;
      else if (compact && !quoted && /[-0-9]/.test(source[i])) {
        // JSON syntax is already checked. Compare the signed window's
        // decimal value with what the SDK can put on the wire again.
        const start = i;
        while (i + 1 < source.length && /[-+0-9.eE]/.test(source[i + 1])) ++i;
        const token = source.slice(start, i + 1);
        const value = Number(token);
        const reject = () => { throw invalid; };
        if (!Number.isFinite(value) || new DecimalToken(token, reject).compare(
            new DecimalToken(String(value), reject))) throw invalid;
      }
    }
    if (fields !== 0 || !data || typeof data !== 'object' || Array.isArray(data)) throw invalid;
    checkWebDimensions(data, dimensions, invalid);
    if (!compact) {
      const reject = () => { throw invalid; };
      if (checkWireNumbers(data, null, reject, lossy, writeReceipt) && missingSource) {
        // Older revivers omit context.source. Reparse only when a number
        // actually appeared in a checked part of the response or receipt.
        const chatLossy = writeReceipt && data.object === 'chat.completion' ? new WeakMap() : null;
        checkWireNumbers(receiptJson(source, responseId, 'recovery declaration', object, true, recoveryEventBytes,
          null, chatLossy), null, reject, chatLossy, writeReceipt);
      }
    }
    // The official SDK eagerly builds output_text. Check the rows it will
    // traverse before it can throw a bare TypeError on a damaged receipt.
    if (!compact && data.object === 'response') {
      const id = responseId ?? (shortText(data.id, 1024) ? data.id : undefined);
      if (!Array.isArray(data.output) || data.output.some(row => !object(row) ||
          (row.type === 'message' && (!Array.isArray(row.content) ||
            row.content.some(part => !object(part) ||
              (part.type === 'output_text' && typeof part.text !== 'string')))))) {
        throw new ResponseStreamProtocolError('Invalid SDK response output', id);
      }
      // The SDK replaces a supplied projection even when it conflicts.
      checkProjection(data, id);
    }
    // An archived Fetch response has no associated SDK promise. Keep the
    // checked body exactly as recorded, including legacy internal states.
    if (compact === 'archive') return data;
    // Older SDKs treat mixed-case JSON as text before decorating the
    // resource. Fetch headers can be immutable. Normalize only the private
    // promise used for parsing and pass through the original body.
    if (media.split(';')[0].trim() !== expected && request.responsePromise?.then) {
      const headers = new Headers(h);
      headers.set('content-type', media.replace(/^[^;]+/, expected));
      const response = new Response(wire.body, {headers, status: wire.status});
      request.responsePromise = request.responsePromise.then(props => ({...props, response}));
    }
    if (compact === 'public') {
      const decoded = await request;
      if (!isDeepStrictEqual(decoded, data)) throw invalid;
      return decoded;
    }
  } catch (error) {
    if (compact !== 'archive') await wire.body?.cancel().catch(() => {});
    throw error;
  }
  return request;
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
function guardOperationHeaders(scoped, responseId) {
  function checkDefaults() {
    if (!explicitHeaders(scoped, ['idempotency-key', 'x-stainless-retry-count'])) {
      throw new ResponseStreamProtocolError('Remove default operation headers before writing', responseId);
    }
  }
  checkDefaults();
  if (typeof scoped.buildHeaders === 'function') {
    // The SDK merges fetchOptions after buildHeaders on this private copy.
    scoped.fetchOptions = {...scoped.fetchOptions};
    recoveryOptions(scoped, undefined, responseId);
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
        throw new ResponseStreamProtocolError('Unexpected SDK operation headers', responseId);
      }
      return headers;
    };
  }
  return scoped;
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

function operationClient(client, responseId, writing = true) {
  if (typeof client.buildHeaders !== 'function') {
    return writing ? guardOperationHeaders(client, responseId) : client;
  }
  const scoped = client.withOptions?.(requestCopyOptions(client));
  if (!scoped || scoped === client || typeof scoped.buildHeaders !== 'function') {
    throw new ResponseStreamProtocolError('Expected a private SDK request client', responseId);
  }
  if (writing) return guardOperationHeaders(scoped, responseId);
  scoped.fetchOptions = {...scoped.fetchOptions};
  return scoped;
}

function responseAPI(client, path, responseId, beta = false, writing = false) {
  if (typeof beta !== 'boolean') {
    throw new ResponseStreamProtocolError('Invalid stored response selectors', responseId);
  }
  // Ask the SDK for the unprojected target. Only selectors explicitly
  // validated by the caller below may be added to the GET request.
  if (!explicitHeaders(client, ['openai-beta'])) {
    throw new ResponseStreamProtocolError('Remove the default OpenAI-Beta header before recovery', responseId);
  }
  const original = client;
  client = operationClient(original, responseId, writing);
  if (!explicitHeaders(client, ['openai-beta'])) {
    throw new ResponseStreamProtocolError('Remove the default OpenAI-Beta header before recovery', responseId);
  }
  if (/[?#]/.test(client.baseURL ?? '') ||
      (typeof client.buildURL === 'function' && /[?#]/.test(client.buildURL(path, {})))) {
    throw new ResponseStreamProtocolError('Unexpected SDK query on recovery request', responseId);
  }
  // withOptions shares the original query object. Detach it after the
  // preflight, before the SDK can await credentials or build a page URL.
  if (client !== original && client._options?.defaultQuery) {
    client._options = {...client._options, defaultQuery:{}};
  }
  const named = beta && client.beta?.responses;
  return { api: named || client.responses, named, query: beta && !named ? { beta: 'true' } : undefined };
}

export function snapshotToolHistory(history, responseId) {
  // structuredClone cannot copy JSON.rawJSON. Share only those immutable
  // scalars. Take one snapshot of the containing arrays and records before
  // any asynchronous work, without invoking an application toJSON method.
  const seen = new Map();
  function copy(value) {
    if (JSON.isRawJSON?.(value)) return value;
    if (value === null || typeof value !== 'object') {
      if (typeof value === 'function' || typeof value === 'symbol') throw new TypeError();
      return value;
    }
    if (seen.has(value)) return seen.get(value);
    if (!Array.isArray(value) && ![null, Object.prototype].includes(Object.getPrototypeOf(value))) {
      return structuredClone(value);
    }
    const out = Array.isArray(value) ? new Array(value.length) : {};
    seen.set(value, out);
    for (const [key, child] of Object.entries(value)) {
      Object.defineProperty(out, key, { value:copy(child), enumerable:true, writable:true, configurable:true });
    }
    return out;
  }
  try { return copy(history); } catch {
    throw new ResponseStreamProtocolError('Invalid local tool history', responseId);
  }
}

export function checkOriginalTools(request,id,history,approvals,version) {
  if (request.multi_agent?.enabled !== true && (version != null || !Object.hasOwn(request,'tool_choice'))) return false;
  callsFor(request,false,id,approvals,history,undefined,version);
  return true;
}

// Retain the exported name used by earlier follow-up clients.
export {checkOriginalTools as checkAgentTools};

function storedChecks(request, responseId, toolHistory, mcpApprovalRequests, legacyQueue, promptVersion, multiAgent, cursor) {
  if (cursor != null || legacyQueue != null || promptVersion != null) {
    // Preserve checkpoint mismatch errors before validating the new message body.
    requestContext(request, responseId, cursor, toolHistory, mcpApprovalRequests, true, legacyQueue, promptVersion);
  } else {
    submittedParts(request,responseId,toolHistory);
  }
  // The named selector is independent of beta=true and of prompt use.
  const catalog = promptCatalog(promptVersion,responseId);
  const agents = historyHas(agentHistoryRow,catalog?.[1],request,toolHistory);
  if (!multiAgent && (request.multi_agent !== undefined || agents))
    throw new ResponseStreamProtocolError('Named multi-agent history or configuration requires its original selector',responseId);
  // Malformed containers can hide every row. A registered prefix must
  // resolve its originals together with the tail below.
  if (!catalog && toolHistory != null) {
    if (historyHas(agentHistoryRow,[],null,toolHistory)) resolveRegisteredCalls([],request,toolHistory,responseId);
    else toolInputs(request,toolHistory,responseId);
  }
  const checked = checkOriginalTools(request,responseId,toolHistory,mcpApprovalRequests,promptVersion);
  if (promptVersion != null) {
    // Snapshot the registered definition without expanding defaults. A
    // synthesized field could push a valid definition over the byte limit.
    if (catalog && !checked) {
      // A missing original must stop lookup and cancellation before SDK I/O.
      if (agents || historyHas(searchHistoryRow,catalog[1],request,toolHistory) ||
          catalog[1].some(t => itemReference(t) || projectedResult(t) || registeredHistory.includes(t?.type))) {
        callsFor(request,false,responseId,mcpApprovalRequests,toolHistory,undefined,promptVersion);
      } else {
        // Even a message-only template may have a live search override.
        registeredTail(catalog[1],request,toolHistory,responseId,multiAgent,false,false,catalog[0]);
      }
    }
    promptVersion = {id:promptVersion.id,version:promptVersion.version,object:'prompt.version',
      definition:snapshotToolHistory(promptVersion.definition,responseId)};
  }
  // The caller's local evidence must survive both transport and iteration.
  return { request, responseId, legacyQueue: structuredClone(legacyQueue), promptVersion,
    toolHistory: snapshotToolHistory(toolHistory, responseId),
    mcpApprovalRequests: structuredClone(mcpApprovalRequests) };
}

function checkLookupTarget(checks, cursor, context = checks.request) {
  const {responseId, toolHistory, mcpApprovalRequests} = checks;
  if (responseId != null)
    checkResponseOrigin(responseId, context, responseId, {identity:cursor?._progressIdentity});
  // Validate the supplied originals even before a first lookup by key.
  // Only comparison with an unknown ID must wait for the reply.
  if (toolHistory != null || mcpApprovalRequests != null) localResponseCalls(checks);
}

function requireStoredId(responseId) {
  if (typeof responseId !== 'string' || !/^resp_[A-Za-z0-9_-]{1,123}$/.test(responseId)) {
    throw new ResponseStreamProtocolError('Expected a stored response ID');
  }
}

/** Send one marked SDK lookup. Never recreate a missing resource or dispatch tools. */
export async function recoverStoredResponse(client, request, { key, capabilities, multiAgent = false, beta, pending:previous,
  responseId, toolHistory, mcpApprovalRequests, legacyQueue, promptVersion, signal } = {}) {
  if (responseId != null) requireStoredId(responseId);
  const receipt = capabilities?.responses?.creation_receipt;
  if (receipt?.header !== 'Idempotency-Key' || receipt.requires_store !== true ||
      receipt.lookup_field !== 'q4t_replay_only' || receipt.lookup_value !== true ||
      receipt.recovery !== 'retrieve_original_resource_or_stream' ||
      receipt.missing_receipt !== 'stored_write_outcome_unknown') {
    throw new ResponseStreamProtocolError('Stored Response lookup is unavailable', responseId);
  }
  if (typeof key !== 'string' || !key.length || key.length > 255 || /[^!-+\--~]/.test(key) ||
      typeof multiAgent !== 'boolean') {
    throw new ResponseStreamProtocolError('Invalid lookup key or selector', responseId);
  }
  // A null request header clears a default added during async assembly.
  const headers = { 'Idempotency-Key': key, 'OpenAI-Beta': multiAgent ? 'responses_multi_agent=v1' : null };
  const original = storedRequest(request, responseId);
  const checks = storedChecks(original, responseId, toolHistory, mcpApprovalRequests, legacyQueue, promptVersion, multiAgent);
  bindPoll(checks, beta, multiAgent, previous);
  // PlanResponseCreationReceipt replays with the unexpanded POST's selectors.
  checks.retrievalInclude = original.include ?? [];
  checkLookupTarget(checks);
  const { api, query } = responseAPI(client, '/responses', responseId, beta, true);
  const options = { headers, ...recoveryOptions(client, signal, responseId) };
  if (query) options.query = query;
  const pending = api.create({ ...original, q4t_replay_only: true }, options);
  const consume = async events => {
    // Only a confirmed progress position can supply a previously unknown
    // ID. A bad first event or an uncommitted terminal cannot do so.
    const cursor = new ResponseStreamCursor();
    try {
      return await readResponseTerminal(recoveryEvents(events, original, responseId, checks.legacyQueue), {...checks, cursor});
    } catch (error) {
      if (error instanceof ResponseStreamProtocolError || error instanceof ResponseStreamError) {
        error.response_id = responseId ?? (cursor.sequence_number == null ? undefined : cursor.response_id);
      }
      throw error;
    }
  };
  const resource = await checkedRecoveryReply(pending, responseId, original.stream ? consume : null, {signal});
  if (original.stream) return recoveredResource(resource, checks);
  try {
    return readResponseResource(recoveredResource(resource, checks), checks);
  } catch (error) {
    // A rejected JSON reply has no committed progress to establish a new ID.
    if (error instanceof ResponseStreamProtocolError) error.response_id = responseId;
    throw error;
  }
}

// Cancel returns the stored snapshot. Web images are synthesized separately
// for selected views. Scores and encrypted reasoning still require generation.
export const cancellationInclude = Object.freeze([
  'file_search_call.results', 'web_search_call.action.sources',
  'message.input_image.image_url', 'computer_call_output.output.image_url',
  'code_interpreter_call.outputs', 'reasoning.encrypted_content', 'message.output_text.logprobs',
]);
const retrievalFields = new Set([...cancellationInclude, 'web_search_call.results']);

const writeRoot = '/v1/conversations';
const writeItem = writeRoot + '/{conversation_id}';
const writeChat = '/v1/chat/completions/{completion_id}';

function writeLookup(target, request, key, capabilities, storedToolItems, storedMessageItems) {
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid stored write lookup'); };
  if (typeof target !== 'string' || typeof key !== 'string' || !key.length || key.length > 255 ||
      /[^!-+\--~]/.test(key)) invalid();
  const [path, query, ...rest] = target.split('?');
  const match = /^\/v1\/conversations\/([a-zA-Z0-9_-]{1,128})(\/items)?$/.exec(path);
  const chat = /^\/v1\/chat\/completions\/([a-zA-Z0-9_-]{1,128})$/.exec(path);
  if (path !== writeRoot && !match && !chat) invalid();
  const route = match ? writeItem + (match[2] || '') : chat ? writeChat : writeRoot;
  const append = route === writeItem + '/items';
  const includes = new Set();
  // Check the selectors without normalizing the query used for identity.
  if (query !== undefined && chat) {
    if (rest.length || query.length > 8192) invalid();
    const [name, value, ...extra] = query.split('=');
    if (!value || extra.length) invalid();
    let field, tag;
    try {
      field = decodeURIComponent(name);
      tag = decodeURIComponent(value);
    } catch { invalid(); }
    if (field !== 'q4t_history_id' || tag.length !== 32 || /[^0-9a-f]/.test(tag)) invalid();
    const history = capabilities?.stored_chat?.history;
    if (history?.query !== field || history.mismatch !== 'stored_chat_history_changed' ||
        !Array.isArray(history.operations) || !history.operations.includes('metadata_update')) {
      throw new ResponseStreamProtocolError('Stored Chat history condition is unavailable');
    }
  } else if (query !== undefined) {
    if (!append || rest.length || query.length > 8192 || !/^[a-zA-Z0-9_%=&.\[\]]+$/.test(query)) invalid();
    const style = new Set();
    for (const field of query.split('&')) {
      const [name, value, ...extra] = field.split('=');
      if (!value || extra.length) invalid();
      try {
        style.add(decodeURIComponent(name));
        const selector = decodeURIComponent(value);
        if (!retrievalFields.has(selector)) invalid();
        includes.add(selector);
      } catch { invalid(); }
    }
    if (style.size !== 1 || !(style.has('include') || style.has('include[]'))) invalid();
  }
  const receipt = capabilities?.application_state?.stored_write_receipts;
  if (receipt?.header !== 'Idempotency-Key' || receipt.match !== 'same_client_key_target_and_body' ||
      receipt.lookup_field !== 'q4t_replay_only' || receipt.lookup_value !== true ||
      receipt.missing_receipt !== 'stored_write_outcome_unknown' ||
      !Array.isArray(receipt.post_paths) || !receipt.post_paths.includes(route)) {
    throw new ResponseStreamProtocolError('Stored write lookup is unavailable');
  }
  if (!object(request)) invalid();
  let original;
  try { original = structuredClone(request); } catch { invalid(); }
  if (!object(original) || Object.getPrototypeOf(original) !== Object.prototype ||
      Object.values(original).some(v => v === undefined)) invalid();
  if (route === writeRoot ? Object.keys(original).some(k => !['metadata', 'items'].includes(k))
    : !keys(original, [append ? 'items' : 'metadata'])) invalid();
  const { items, metadata } = original;
  if ((append || items != null) && (!Array.isArray(items) || items.length > 20 ||
      Array.from(items).some(item => !object(item)))) invalid();
  if (metadata != null && (!object(metadata) || Object.getPrototypeOf(metadata) !== Object.prototype ||
      Object.keys(metadata).length > 16 ||
      Object.entries(metadata).some(([k, v]) => codePoints(k) > 64 ||
        typeof v !== 'string' || codePoints(v) > 512))) invalid();
  const saved = writeOriginalTools(append, items, storedToolItems, includes);
  writeOriginalMessages(append, items, storedMessageItems, includes, saved);
  return { route, identifier: match?.[1] ?? chat?.[1], original, includes, saved };
}

function writeMessageContent(content, includes) {
  if (typeof content === 'string') return [{ type: 'input_text', text: content }];
  if (!Array.isArray(content)) return null;
  const parts = [];
  for (const part of content) {
    if (!object(part) || !part.type) return null;
    const projected = { ...part };
    if (part.type === 'input_image' && Object.hasOwn(part, 'image_url') &&
        !includes.has('message.input_image.image_url')) projected.image_url = null;
    if (part.type === 'output_text' && (!includes.has('message.output_text.logprobs') ||
        !Object.hasOwn(part, 'logprobs'))) projected.logprobs = [];
    parts.push(projected);
  }
  return parts;
}

function writePublicTools(tools, top = true) {
  // Only credential fields on declarations are private. Keep the same
  // property names inside user schemas.
  for (const tool of tools) {
    if (!object(tool)) continue;
    if (top && tool.type === 'function') {
      tool.parameters ??= null;
      tool.strict ??= null;
    } else if (tool.type === 'mcp') {
      delete tool.headers;
      delete tool.authorization;
    } else if (tool.type === 'namespace' && Array.isArray(tool.tools)) {
      writePublicTools(tool.tools, false);
    } else if (tool.type === 'shell' || tool.type === 'code_interpreter') {
      const box = tool.type === 'shell' ? tool.environment : tool.container;
      const policy = box?.network_policy;
      const secrets = policy?.domain_secrets;
      if (secrets != null && !(Array.isArray(secrets) && !secrets.length)) delete policy.domain_secrets;
    }
  }
}

function writeProjection(expected, includes) {
  const kind = expected.type;
  if (kind === 'message' && Object.hasOwn(expected, 'content')) {
    expected.content = writeMessageContent(expected.content, includes);
    if (expected.content === null) return false;
  }
  if (kind === 'custom_tool_call' || kind === 'custom_tool_call_output') {
    delete expected.status;
    delete expected.created_by;
  }
  if (['additional_tools', 'tool_search_output'].includes(kind) && Array.isArray(expected.tools)) {
    expected.tools = snapshotToolHistory(expected.tools);
    writePublicTools(expected.tools);
  }
  const fields = { file_search_call: 'results', web_search_call: 'results',
    code_interpreter_call: 'outputs', reasoning: 'encrypted_content' };
  if (Object.hasOwn(fields, kind) && Object.hasOwn(expected, fields[kind]) &&
      !includes.has(kind + '.' + fields[kind])) expected[fields[kind]] = null;
  if (kind === 'web_search_call' && !includes.has('web_search_call.action.sources') &&
      object(expected.action)) {
    expected.action = { ...expected.action };
    delete expected.action.sources;
  }
  if (kind === 'computer_call_output' && !includes.has('computer_call_output.output.image_url') &&
      object(expected.output)) {
    expected.output = { ...expected.output };
    delete expected.output.image_url;
  }
  return true;
}

// BEGIN generated conversation shapes (tools/serve_responses/receipt_shapes.py)
const conversationShapes = {
  'additional_tools': 431,
  'apply_patch_call': 356,
  'apply_patch_call_output': 359,
  'code_interpreter_call': 92,
  'compaction': 331,
  'computer_call': 54,
  'computer_call_output': 129,
  'configuration_update': 441,
  'custom_tool_call': 122,
  'custom_tool_call_output': 119,
  'file_search_call': 19,
  'function_call': 415,
  'function_call_output': 124,
  'image_generation_call': 429,
  'local_shell_call': 449,
  'local_shell_call_output': 453,
  'mcp_approval_request': 459,
  'mcp_approval_response': 461,
  'mcp_call': 472,
  'mcp_list_tools': 457,
  'message': 413,
  'program': 442,
  'program_output': 445,
  'reasoning': 81,
  'shell_call': 337,
  'shell_call_output': 346,
  'tool_search_call': 135,
  'tool_search_output': 329,
  'web_search_call': 73,
};
const outputShapes = {
  'additional_tools': 431,
  'apply_patch_call': 356,
  'apply_patch_call_output': 359,
  'code_interpreter_call': 92,
  'compaction': 331,
  'computer_call': 54,
  'computer_call_output': 129,
  'custom_tool_call': 122,
  'custom_tool_call_output': 479,
  'file_search_call': 19,
  'function_call': 476,
  'function_call_output': 124,
  'image_generation_call': 429,
  'local_shell_call': 449,
  'local_shell_call_output': 453,
  'mcp_approval_request': 459,
  'mcp_approval_response': 461,
  'mcp_call': 478,
  'mcp_list_tools': 457,
  'message': 475,
  'program': 442,
  'program_output': 445,
  'reasoning': 81,
  'shell_call': 337,
  'shell_call_output': 346,
  'tool_search_call': 135,
  'tool_search_output': 329,
  'web_search_call': 73,
};
const compactAgentShapes = {'multi_agent_call': 529, 'multi_agent_call_output': 536, 'message': 538};
const appendMessageShape = 494;
const legacyReceiptMessage = 508;
const functionResultShape = 516;
const actionInputShapes = {'shell_call': 541, 'shell_call_output': 544, 'local_shell_call': 449, 'local_shell_call_output': 545, 'apply_patch_call': 546, 'apply_patch_call_output': 547, 'computer_call': 54, 'computer_call_output': 549};
const storedShellShape = 550;
const conversationNodes = [
  {"type":"string"},  // 0
  {"type":"array","items":0},  // 1
  {"type":"null"},  // 2
  {"type":"number"},  // 3
  {"const":false},  // 4
  {"const":true},  // 5
  {"anyOf":[0,3,4,5]},  // 6
  {"type":"object","properties":{},"required":[],"additionalProperties":6},  // 7
  {"anyOf":[2,7]},  // 8
  {"type":"object","properties":{"attributes":8,"file_id":0,"filename":0,"score":3,"text":0},"required":[],"additionalProperties":false},  // 9
  {"type":"array","items":9},  // 10
  {"anyOf":[2,10]},  // 11
  {"const":"in_progress"},  // 12
  {"const":"completed"},  // 13
  {"const":"incomplete"},  // 14
  {"const":"searching"},  // 15
  {"const":"failed"},  // 16
  {"enum":["in_progress","completed","incomplete","searching","failed"]},  // 17
  {"const":"file_search_call"},  // 18
  {"type":"object","properties":{"id":0,"queries":1,"results":11,"status":17,"type":18},"required":["id","queries","status","type"],"additionalProperties":false},  // 19
  {"const":"left"},  // 20
  {"const":"right"},  // 21
  {"const":"wheel"},  // 22
  {"const":"back"},  // 23
  {"const":"forward"},  // 24
  {"enum":["left","right","wheel","back","forward"]},  // 25
  {"anyOf":[2,1]},  // 26
  {"const":"click"},  // 27
  {"type":"object","properties":{"button":25,"keys":26,"type":27,"x":3,"y":3},"required":["button","type","x","y"],"additionalProperties":false},  // 28
  {"const":"double_click"},  // 29
  {"type":"object","properties":{"keys":26,"type":29,"x":3,"y":3},"required":["keys","type","x","y"],"additionalProperties":false},  // 30
  {"type":"object","properties":{"x":3,"y":3},"required":["x","y"],"additionalProperties":false},  // 31
  {"type":"array","items":31},  // 32
  {"const":"drag"},  // 33
  {"type":"object","properties":{"keys":26,"path":32,"type":33},"required":["path","type"],"additionalProperties":false},  // 34
  {"const":"keypress"},  // 35
  {"type":"object","properties":{"keys":1,"type":35},"required":["keys","type"],"additionalProperties":false},  // 36
  {"const":"move"},  // 37
  {"type":"object","properties":{"keys":26,"type":37,"x":3,"y":3},"required":["type","x","y"],"additionalProperties":false},  // 38
  {"const":"screenshot"},  // 39
  {"type":"object","properties":{"type":39},"required":["type"],"additionalProperties":false},  // 40
  {"const":"scroll"},  // 41
  {"type":"object","properties":{"keys":26,"scroll_x":3,"scroll_y":3,"type":41,"x":3,"y":3},"required":["scroll_x","scroll_y","type","x","y"],"additionalProperties":false},  // 42
  {"const":"type"},  // 43
  {"type":"object","properties":{"text":0,"type":43},"required":["text","type"],"additionalProperties":false},  // 44
  {"const":"wait"},  // 45
  {"type":"object","properties":{"type":45},"required":["type"],"additionalProperties":false},  // 46
  {"anyOf":[28,30,34,36,38,40,42,44,46]},  // 47
  {"type":"array","items":47},  // 48
  {"anyOf":[2,0]},  // 49
  {"type":"object","properties":{"code":49,"id":0,"message":49},"required":["id"],"additionalProperties":false},  // 50
  {"type":"array","items":50},  // 51
  {"enum":["in_progress","completed","incomplete"]},  // 52
  {"const":"computer_call"},  // 53
  {"type":"object","properties":{"action":47,"actions":48,"call_id":0,"id":0,"pending_safety_checks":51,"status":52,"type":53},"required":["call_id","id","pending_safety_checks","status","type"],"additionalProperties":false},  // 54
  {"const":"url"},  // 55
  {"type":"object","properties":{"type":55,"url":0},"required":["type","url"],"additionalProperties":false},  // 56
  {"type":"array","items":56},  // 57
  {"const":"search"},  // 58
  {"type":"object","properties":{"queries":1,"query":0,"sources":57,"type":58},"required":["type"],"additionalProperties":false},  // 59
  {"const":"open_page"},  // 60
  {"type":"object","properties":{"type":60,"url":49},"required":["type"],"additionalProperties":false},  // 61
  {"const":"find_in_page"},  // 62
  {"type":"object","properties":{"pattern":0,"type":62,"url":0},"required":["pattern","type","url"],"additionalProperties":false},  // 63
  {"anyOf":[59,61,63]},  // 64
  {"const":"web_search_call"},  // 65
  {"const":"image_result"},  // 66
  {"anyOf":[0,2]},  // 67
  {"type":"integer"},  // 68
  {"anyOf":[68,2]},  // 69
  {"type":"object","properties":{"type":66,"image_url":0,"source_website_url":0,"thumbnail_url":67,"caption":67,"image_width":69,"image_height":69,"thumbnail_width":69,"thumbnail_height":69},"required":["type","image_url","source_website_url"],"additionalProperties":false},  // 70
  {"type":"array","items":70},  // 71
  {"anyOf":[71,2]},  // 72
  {"type":"object","properties":{"action":64,"id":0,"status":17,"type":65,"results":72},"required":["id","status","type"],"additionalProperties":false},  // 73
  {"const":"reasoning_text"},  // 74
  {"type":"object","properties":{"text":0,"type":74},"required":["text","type"],"additionalProperties":false},  // 75
  {"type":"array","items":75},  // 76
  {"const":"summary_text"},  // 77
  {"type":"object","properties":{"text":0,"type":77},"required":["text","type"],"additionalProperties":false},  // 78
  {"type":"array","items":78},  // 79
  {"const":"reasoning"},  // 80
  {"type":"object","properties":{"content":76,"encrypted_content":49,"id":0,"status":52,"summary":79,"type":80},"required":["id","summary","type"],"additionalProperties":false},  // 81
  {"const":"logs"},  // 82
  {"type":"object","properties":{"logs":0,"type":82},"required":["logs","type"],"additionalProperties":false},  // 83
  {"const":"image"},  // 84
  {"type":"object","properties":{"type":84,"url":0},"required":["type","url"],"additionalProperties":false},  // 85
  {"anyOf":[83,85]},  // 86
  {"type":"array","items":86},  // 87
  {"anyOf":[2,87]},  // 88
  {"const":"interpreting"},  // 89
  {"enum":["in_progress","completed","incomplete","failed","interpreting"]},  // 90
  {"const":"code_interpreter_call"},  // 91
  {"type":"object","properties":{"code":49,"container_id":0,"id":0,"outputs":88,"status":90,"type":91},"required":["code","container_id","id","outputs","status","type"],"additionalProperties":false},  // 92
  {"const":"direct"},  // 93
  {"type":"object","properties":{"type":93},"required":["type"],"additionalProperties":false},  // 94
  {"const":"program"},  // 95
  {"type":"object","properties":{"caller_id":0,"type":95},"required":["caller_id","type"],"additionalProperties":false},  // 96
  {"anyOf":[2,94,96]},  // 97
  {"const":"explicit"},  // 98
  {"const":"30m"},  // 99
  {"const":"12h"},  // 100
  {"enum":["30m","12h"]},  // 101
  {"type":"object","properties":{"mode":98,"ttl":101},"required":["mode"],"additionalProperties":false},  // 102
  {"const":"input_text"},  // 103
  {"type":"object","properties":{"prompt_cache_breakpoint":102,"text":0,"type":103},"required":["text","type"],"additionalProperties":false},  // 104
  {"const":"low"},  // 105
  {"const":"high"},  // 106
  {"const":"auto"},  // 107
  {"const":"original"},  // 108
  {"enum":["low","high","auto","original"]},  // 109
  {"const":"input_image"},  // 110
  {"type":"object","properties":{"detail":109,"file_id":49,"image_url":49,"prompt_cache_breakpoint":102,"type":110},"required":["detail","type"],"additionalProperties":false},  // 111
  {"enum":["low","high","auto"]},  // 112
  {"const":"input_file"},  // 113
  {"type":"object","properties":{"detail":112,"file_data":0,"file_id":49,"file_url":0,"filename":0,"prompt_cache_breakpoint":102,"type":113},"required":["type"],"additionalProperties":false},  // 114
  {"anyOf":[104,111,114]},  // 115
  {"type":"array","items":115},  // 116
  {"anyOf":[0,116]},  // 117
  {"const":"custom_tool_call_output"},  // 118
  {"type":"object","properties":{"call_id":0,"caller":97,"id":0,"output":117,"type":118},"required":["call_id","output","type"],"additionalProperties":false},  // 119
  {"enum":[false,true]},  // 120
  {"const":"custom_tool_call"},  // 121
  {"type":"object","properties":{"async":120,"call_id":0,"caller":97,"id":0,"input":0,"name":0,"namespace":0,"type":121},"required":["call_id","input","name","type"],"additionalProperties":false},  // 122
  {"const":"function_call_output"},  // 123
  {"type":"object","properties":{"call_id":0,"caller":97,"created_by":0,"id":0,"name":0,"namespace":0,"output":117,"status":52,"type":123},"required":["id","output","status","type"],"additionalProperties":false},  // 124
  {"const":"computer_screenshot"},  // 125
  {"type":"object","properties":{"file_id":0,"image_url":0,"type":125},"required":["type"],"additionalProperties":false},  // 126
  {"enum":["in_progress","completed","incomplete","failed"]},  // 127
  {"const":"computer_call_output"},  // 128
  {"type":"object","properties":{"acknowledged_safety_checks":51,"call_id":0,"created_by":0,"id":0,"output":126,"status":127,"type":128},"required":["call_id","id","output","status","type"],"additionalProperties":false},  // 129
  {},  // 130
  {"const":"server"},  // 131
  {"const":"client"},  // 132
  {"enum":["server","client"]},  // 133
  {"const":"tool_search_call"},  // 134
  {"type":"object","properties":{"arguments":130,"call_id":49,"created_by":0,"execution":133,"id":0,"status":52,"type":134},"required":["arguments","call_id","execution","id","status","type"],"additionalProperties":false},  // 135
  {"const":"programmatic"},  // 136
  {"enum":["direct","programmatic"]},  // 137
  {"type":"array","items":137},  // 138
  {"anyOf":[2,138]},  // 139
  {"type":"object","properties":{},"required":[],"additionalProperties":130},  // 140
  {"anyOf":[2,140]},  // 141
  {"anyOf":[2,4,5]},  // 142
  {"const":"function"},  // 143
  {"type":"object","properties":{"allowed_callers":139,"async":120,"defer_loading":120,"description":49,"name":0,"output_schema":141,"parameters":141,"strict":142,"type":143},"required":["name","parameters","strict","type"],"additionalProperties":false},  // 144
  {"const":"eq"},  // 145
  {"const":"ne"},  // 146
  {"const":"gt"},  // 147
  {"const":"gte"},  // 148
  {"const":"lt"},  // 149
  {"const":"lte"},  // 150
  {"const":"in"},  // 151
  {"const":"nin"},  // 152
  {"enum":["eq","ne","gt","gte","lt","lte","in","nin"]},  // 153
  {"anyOf":[0,3]},  // 154
  {"type":"array","items":154},  // 155
  {"anyOf":[0,3,4,5,155]},  // 156
  {"type":"object","properties":{"key":0,"type":153,"value":156},"required":["key","type","value"],"additionalProperties":false},  // 157
  {"type":"array","items":130},  // 158
  {"const":"and"},  // 159
  {"const":"or"},  // 160
  {"enum":["and","or"]},  // 161
  {"type":"object","properties":{"filters":158,"type":161},"required":["filters","type"],"additionalProperties":false},  // 162
  {"anyOf":[2,157,162]},  // 163
  {"type":"object","properties":{"embedding_weight":3,"text_weight":3},"required":["embedding_weight","text_weight"],"additionalProperties":false},  // 164
  {"const":"default-2024-11-15"},  // 165
  {"enum":["auto","default-2024-11-15"]},  // 166
  {"type":"object","properties":{"hybrid_search":164,"ranker":166,"score_threshold":3},"required":[],"additionalProperties":false},  // 167
  {"const":"file_search"},  // 168
  {"type":"object","properties":{"filters":163,"max_num_results":3,"ranking_options":167,"type":168,"vector_store_ids":1},"required":["type","vector_store_ids"],"additionalProperties":false},  // 169
  {"const":"computer"},  // 170
  {"type":"object","properties":{"type":170},"required":["type"],"additionalProperties":false},  // 171
  {"const":"windows"},  // 172
  {"const":"mac"},  // 173
  {"const":"linux"},  // 174
  {"const":"ubuntu"},  // 175
  {"const":"browser"},  // 176
  {"enum":["windows","mac","linux","ubuntu","browser"]},  // 177
  {"const":"computer_use_preview"},  // 178
  {"type":"object","properties":{"display_height":3,"display_width":3,"environment":177,"type":178},"required":["display_height","display_width","environment","type"],"additionalProperties":false},  // 179
  {"type":"boolean"},  // 180
  {"type":"string","minLength":1,"pattern":"^(?=[A-Za-z0-9.-]{1,253}(?![\\s\\S]))[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\\.?(?![\\s\\S])"},  // 181
  {"type":"array","maxItems":100,"items":181},  // 182
  {"anyOf":[182,2]},  // 183
  {"type":"object","properties":{"allowed_domains":183,"blocked_domains":183},"required":[],"additionalProperties":false},  // 184
  {"anyOf":[184,2]},  // 185
  {"const":"medium"},  // 186
  {"enum":["low","high","medium"]},  // 187
  {"const":"web_search"},  // 188
  {"const":"web_search_2025_08_26"},  // 189
  {"enum":["web_search","web_search_2025_08_26"]},  // 190
  {"const":"approximate"},  // 191
  {"type":"string","pattern":"^[^\\r\\n\\u0000]*(?![\\s\\S])","x-q4t-max-utf8-bytes":256},  // 192
  {"anyOf":[192,2]},  // 193
  {"type":"string","pattern":"^[A-Z]{2}(?![\\s\\S])"},  // 194
  {"anyOf":[194,2]},  // 195
  {"type":"object","properties":{"type":191,"city":193,"country":195,"region":193,"timezone":193},"required":[],"additionalProperties":false},  // 196
  {"anyOf":[196,2]},  // 197
  {"enum":["default","unlimited"]},  // 198
  {"enum":["text","image"]},  // 199
  {"type":"array","minItems":1,"maxItems":2,"uniqueItems":true,"items":199},  // 200
  {"type":"integer","minimum":1,"maximum":128},  // 201
  {"type":"object","properties":{"max_results":201,"caption":180},"required":[],"additionalProperties":false},  // 202
  {"required":["image_settings"]},  // 203
  {"contains":84},  // 204
  {"required":["search_content_types"],"properties":{"search_content_types":204}},  // 205
  {"if":203,"then":205},  // 206
  {"type":"object","properties":{"external_web_access":180,"filters":185,"search_context_size":187,"type":190,"user_location":197,"return_token_budget":198,"search_content_types":200,"image_settings":202},"required":["type"],"additionalProperties":false,"allOf":[206]},  // 207
  {"const":"1g"},  // 208
  {"const":"4g"},  // 209
  {"const":"16g"},  // 210
  {"const":"64g"},  // 211
  {"anyOf":[2,208,209,210,211]},  // 212
  {"const":"disabled"},  // 213
  {"type":"object","properties":{"type":213},"required":["type"],"additionalProperties":false},  // 214
  {"type":"object","properties":{"domain":0,"name":0,"value":0},"required":["domain","name","value"],"additionalProperties":false},  // 215
  {"type":"array","items":215},  // 216
  {"const":"allowlist"},  // 217
  {"type":"object","properties":{"allowed_domains":1,"domain_secrets":216,"type":217},"required":["allowed_domains","type"],"additionalProperties":false},  // 218
  {"anyOf":[214,218]},  // 219
  {"const":"skill_reference"},  // 220
  {"type":"object","properties":{"skill_id":0,"type":220,"version":0},"required":["skill_id","type"],"additionalProperties":false},  // 221
  {"const":"application/zip"},  // 222
  {"const":"base64"},  // 223
  {"type":"object","properties":{"data":0,"media_type":222,"type":223},"required":["data","media_type","type"],"additionalProperties":false},  // 224
  {"const":"inline"},  // 225
  {"type":"object","properties":{"description":0,"name":0,"source":224,"type":225},"required":["description","name","source","type"],"additionalProperties":false},  // 226
  {"anyOf":[221,226]},  // 227
  {"type":"array","items":227},  // 228
  {"const":"container_auto"},  // 229
  {"type":"object","properties":{"file_ids":1,"memory_limit":212,"network_policy":219,"skills":228,"type":229},"required":["type"],"additionalProperties":false},  // 230
  {"type":"object","properties":{"description":0,"name":0,"path":0},"required":["description","name","path"],"additionalProperties":false},  // 231
  {"type":"array","items":231},  // 232
  {"const":"local"},  // 233
  {"type":"object","properties":{"skills":232,"type":233},"required":["type"],"additionalProperties":false},  // 234
  {"const":"container_reference"},  // 235
  {"type":"object","properties":{"container_id":0,"type":235},"required":["container_id","type"],"additionalProperties":false},  // 236
  {"anyOf":[2,230,234,236]},  // 237
  {"const":"shell"},  // 238
  {"type":"object","properties":{"allowed_callers":139,"environment":237,"type":238},"required":["type"],"additionalProperties":false},  // 239
  {"const":"text"},  // 240
  {"type":"object","properties":{"type":240},"required":["type"],"additionalProperties":false},  // 241
  {"const":"lark"},  // 242
  {"const":"regex"},  // 243
  {"enum":["lark","regex"]},  // 244
  {"const":"grammar"},  // 245
  {"type":"object","properties":{"definition":0,"syntax":244,"type":245},"required":["definition","syntax","type"],"additionalProperties":false},  // 246
  {"anyOf":[241,246]},  // 247
  {"const":"custom"},  // 248
  {"type":"object","properties":{"allowed_callers":139,"async":120,"defer_loading":120,"description":0,"format":247,"name":0,"type":248},"required":["name","type"],"additionalProperties":false},  // 249
  {"const":"tool_search"},  // 250
  {"type":"object","properties":{"description":49,"execution":133,"parameters":130,"type":250},"required":["type"],"additionalProperties":false},  // 251
  {"type":"array","items":199},  // 252
  {"const":"web_search_preview"},  // 253
  {"const":"web_search_preview_2025_03_11"},  // 254
  {"enum":["web_search_preview","web_search_preview_2025_03_11"]},  // 255
  {"type":"object","properties":{"type":191,"city":193,"country":195,"region":193,"timezone":193},"required":["type"],"additionalProperties":false},  // 256
  {"anyOf":[256,2]},  // 257
  {"type":"object","properties":{"search_content_types":252,"search_context_size":187,"type":255,"user_location":257},"required":["type"],"additionalProperties":false},  // 258
  {"const":"apply_patch"},  // 259
  {"type":"object","properties":{"allowed_callers":139,"type":259},"required":["type"],"additionalProperties":false},  // 260
  {"type":"object","properties":{"read_only":120,"tool_names":1},"required":[],"additionalProperties":false},  // 261
  {"anyOf":[2,1,261]},  // 262
  {"const":"connector_dropbox"},  // 263
  {"const":"connector_gmail"},  // 264
  {"const":"connector_googlecalendar"},  // 265
  {"const":"connector_googledrive"},  // 266
  {"const":"connector_microsoftteams"},  // 267
  {"const":"connector_outlookcalendar"},  // 268
  {"const":"connector_outlookemail"},  // 269
  {"const":"connector_sharepoint"},  // 270
  {"enum":["connector_dropbox","connector_gmail","connector_googlecalendar","connector_googledrive","connector_microsoftteams","connector_outlookcalendar","connector_outlookemail","connector_sharepoint"]},  // 271
  {"type":"object","properties":{},"required":[],"additionalProperties":0},  // 272
  {"anyOf":[2,272]},  // 273
  {"const":"always"},  // 274
  {"const":"never"},  // 275
  {"type":"object","properties":{"always":261,"never":261},"required":[],"additionalProperties":false},  // 276
  {"anyOf":[2,274,275,276]},  // 277
  {"const":"mcp"},  // 278
  {"type":"object","properties":{"allowed_callers":139,"allowed_tools":262,"authorization":0,"connector_id":271,"defer_loading":120,"headers":273,"require_approval":277,"server_description":0,"server_label":0,"server_url":0,"tunnel_id":0,"type":278},"required":["server_label","type"],"additionalProperties":false},  // 279
  {"type":"object","properties":{"file_ids":1,"memory_limit":212,"network_policy":219,"type":107},"required":["type"],"additionalProperties":false},  // 280
  {"anyOf":[0,280]},  // 281
  {"const":"code_interpreter"},  // 282
  {"type":"object","properties":{"allowed_callers":139,"container":281,"type":282},"required":["container","type"],"additionalProperties":false},  // 283
  {"const":"programmatic_tool_calling"},  // 284
  {"type":"object","properties":{"type":284},"required":["type"],"additionalProperties":false},  // 285
  {"const":"generate"},  // 286
  {"const":"edit"},  // 287
  {"enum":["auto","generate","edit"]},  // 288
  {"const":"transparent"},  // 289
  {"const":"opaque"},  // 290
  {"enum":["auto","transparent","opaque"]},  // 291
  {"anyOf":[2,105,106]},  // 292
  {"type":"object","properties":{"file_id":0,"image_url":0},"required":[],"additionalProperties":false},  // 293
  {"const":"gpt-image-1"},  // 294
  {"const":"gpt-image-1-mini"},  // 295
  {"const":"gpt-image-2"},  // 296
  {"const":"gpt-image-2-2026-04-21"},  // 297
  {"const":"gpt-image-2.5-sunburst"},  // 298
  {"const":"gpt-image-2.5-sunburst-2026-09-08"},  // 299
  {"const":"gpt-image-2.5-flare"},  // 300
  {"const":"gpt-image-2.5-flare-2026-09-08"},  // 301
  {"const":"gpt-image-1.5"},  // 302
  {"const":"chatgpt-image-latest"},  // 303
  {"anyOf":[0,294,295,296,297,298,299,300,301,302,303]},  // 304
  {"enum":["low","auto"]},  // 305
  {"const":"png"},  // 306
  {"const":"webp"},  // 307
  {"const":"jpeg"},  // 308
  {"enum":["png","webp","jpeg"]},  // 309
  {"const":"xhigh"},  // 310
  {"const":"max"},  // 311
  {"enum":["low","high","auto","medium","xhigh","max"]},  // 312
  {"const":"1024x1024"},  // 313
  {"const":"1024x1536"},  // 314
  {"const":"1536x1024"},  // 315
  {"anyOf":[107,0,313,314,315]},  // 316
  {"const":"image_generation"},  // 317
  {"type":"object","properties":{"action":288,"background":291,"input_fidelity":292,"input_image_mask":293,"model":304,"moderation":305,"output_compression":3,"output_format":309,"partial_images":3,"quality":312,"size":316,"type":317},"required":["type"],"additionalProperties":false},  // 318
  {"const":"local_shell"},  // 319
  {"type":"object","properties":{"type":319},"required":["type"],"additionalProperties":false},  // 320
  {"type":"object","properties":{"allowed_callers":139,"async":120,"defer_loading":120,"description":49,"name":0,"output_schema":141,"parameters":130,"strict":142,"type":143},"required":["name","type"],"additionalProperties":false},  // 321
  {"anyOf":[249,321]},  // 322
  {"type":"array","items":322},  // 323
  {"const":"namespace"},  // 324
  {"type":"object","properties":{"description":0,"name":0,"tools":323,"type":324},"required":["description","name","tools","type"],"additionalProperties":false},  // 325
  {"anyOf":[144,169,171,179,207,239,249,251,258,260,279,283,285,318,320,325]},  // 326
  {"type":"array","items":326},  // 327
  {"const":"tool_search_output"},  // 328
  {"type":"object","properties":{"call_id":49,"created_by":0,"execution":133,"id":0,"status":52,"tools":327,"type":328},"required":["call_id","execution","id","status","tools","type"],"additionalProperties":false},  // 329
  {"const":"compaction"},  // 330
  {"type":"object","properties":{"created_by":0,"encrypted_content":0,"id":0,"type":330},"required":["encrypted_content","id","type"],"additionalProperties":false},  // 331
  {"anyOf":[2,3]},  // 332
  {"type":"object","properties":{"commands":1,"max_output_length":332,"timeout_ms":332},"required":["commands","max_output_length","timeout_ms"],"additionalProperties":false},  // 333
  {"type":"object","properties":{"type":233},"required":["type"],"additionalProperties":false},  // 334
  {"anyOf":[2,334,236]},  // 335
  {"const":"shell_call"},  // 336
  {"type":"object","properties":{"action":333,"call_id":0,"caller":97,"created_by":0,"environment":335,"id":0,"status":52,"type":336},"required":["action","call_id","environment","id","status","type"],"additionalProperties":false},  // 337
  {"const":"timeout"},  // 338
  {"type":"object","properties":{"type":338},"required":["type"],"additionalProperties":false},  // 339
  {"const":"exit"},  // 340
  {"type":"object","properties":{"exit_code":3,"type":340},"required":["exit_code","type"],"additionalProperties":false},  // 341
  {"anyOf":[339,341]},  // 342
  {"type":"object","properties":{"created_by":0,"outcome":342,"stderr":0,"stdout":0},"required":["outcome","stderr","stdout"],"additionalProperties":false},  // 343
  {"type":"array","items":343},  // 344
  {"const":"shell_call_output"},  // 345
  {"type":"object","properties":{"call_id":0,"caller":97,"created_by":0,"id":0,"max_output_length":332,"output":344,"status":52,"type":345},"required":["call_id","id","max_output_length","output","status","type"],"additionalProperties":false},  // 346
  {"const":"create_file"},  // 347
  {"type":"object","properties":{"diff":0,"path":0,"type":347},"required":["diff","path","type"],"additionalProperties":false},  // 348
  {"const":"delete_file"},  // 349
  {"type":"object","properties":{"path":0,"type":349},"required":["path","type"],"additionalProperties":false},  // 350
  {"const":"update_file"},  // 351
  {"type":"object","properties":{"diff":0,"path":0,"type":351},"required":["diff","path","type"],"additionalProperties":false},  // 352
  {"anyOf":[348,350,352]},  // 353
  {"enum":["in_progress","completed"]},  // 354
  {"const":"apply_patch_call"},  // 355
  {"type":"object","properties":{"call_id":0,"caller":97,"created_by":0,"id":0,"operation":353,"status":354,"type":355},"required":["call_id","id","operation","status","type"],"additionalProperties":false},  // 356
  {"enum":["completed","failed"]},  // 357
  {"const":"apply_patch_call_output"},  // 358
  {"type":"object","properties":{"call_id":0,"caller":97,"created_by":0,"id":0,"output":49,"status":357,"type":358},"required":["call_id","id","status","type"],"additionalProperties":false},  // 359
  {"minLength":1},  // 360
  {"allOf":[0,360]},  // 361
  {"type":"integer","minimum":0},  // 362
  {"allOf":[3,362]},  // 363
  {"const":"file_citation"},  // 364
  {"type":"object","properties":{"file_id":361,"filename":361,"index":363,"type":364},"required":["file_id","filename","index","type"],"additionalProperties":false},  // 365
  {"type":"integer","minimum":1},  // 366
  {"allOf":[3,366]},  // 367
  {"const":"url_citation"},  // 368
  {"pattern":"^[A-Za-z][A-Za-z0-9+.-]*:[^\\x00-\\x20\\x7f]*(?![\\s\\S])","x-q4t-max-utf8-bytes":8192},  // 369
  {"allOf":[0,369]},  // 370
  {"type":"object","properties":{"end_index":367,"start_index":363,"title":0,"type":368,"url":370},"required":["end_index","start_index","title","type","url"],"additionalProperties":false},  // 371
  {"minLength":1,"pattern":"^[A-Za-z0-9_-]{1,128}(?![\\s\\S])"},  // 372
  {"allOf":[0,372]},  // 373
  {"minLength":1,"pattern":"^(?!\\.{1,2}$)[^\\\\:/\\x00-\\x1f\\x7f]+(?![\\s\\S])","x-q4t-max-utf8-bytes":1024},  // 374
  {"allOf":[0,374]},  // 375
  {"const":"container_file_citation"},  // 376
  {"type":"object","properties":{"container_id":373,"end_index":367,"file_id":373,"filename":375,"start_index":363,"type":376},"required":["container_id","end_index","file_id","filename","start_index","type"],"additionalProperties":false},  // 377
  {"const":"file_path"},  // 378
  {"type":"object","properties":{"file_id":361,"index":363,"type":378},"required":["file_id","index","type"],"additionalProperties":false},  // 379
  {"anyOf":[365,371,377,379]},  // 380
  {"type":"array","items":380},  // 381
  {"type":"array","items":3},  // 382
  {"type":"integer","minimum":0,"maximum":255},  // 383
  {"items":383},  // 384
  {"allOf":[382,384]},  // 385
  {"maximum":0},  // 386
  {"allOf":[3,386]},  // 387
  {"type":"object","properties":{"bytes":385,"logprob":387,"token":0},"required":["bytes","logprob","token"],"additionalProperties":false},  // 388
  {"type":"array","items":388},  // 389
  {"type":"object","properties":{"bytes":385,"logprob":387,"token":0,"top_logprobs":389},"required":["bytes","logprob","token","top_logprobs"],"additionalProperties":false},  // 390
  {"type":"array","items":390},  // 391
  {"const":"output_text"},  // 392
  {"type":"object","properties":{"annotations":381,"logprobs":391,"text":0,"type":392},"required":["annotations","text","type"],"additionalProperties":false},  // 393
  {"const":"refusal"},  // 394
  {"type":"object","properties":{"refusal":0,"type":394},"required":["refusal","type"],"additionalProperties":false},  // 395
  {"type":"object","properties":{"text":0,"type":240},"required":["text","type"],"additionalProperties":false},  // 396
  {"type":"object","properties":{"detail":109,"file_id":49,"image_url":49,"prompt_cache_breakpoint":102,"type":125},"required":["detail","file_id","image_url","type"],"additionalProperties":false},  // 397
  {"anyOf":[104,111,114,393,395,396,78,75,397]},  // 398
  {"type":"array","items":398},  // 399
  {"const":"commentary"},  // 400
  {"const":"final_answer"},  // 401
  {"anyOf":[2,400,401]},  // 402
  {"const":"user"},  // 403
  {"const":"assistant"},  // 404
  {"const":"system"},  // 405
  {"const":"developer"},  // 406
  {"const":"unknown"},  // 407
  {"const":"critic"},  // 408
  {"const":"discriminator"},  // 409
  {"const":"tool"},  // 410
  {"enum":["user","assistant","system","developer","unknown","critic","discriminator","tool"]},  // 411
  {"const":"message"},  // 412
  {"type":"object","properties":{"content":399,"id":0,"phase":402,"role":411,"status":52,"type":412},"required":["content","id","role","status","type"],"additionalProperties":false},  // 413
  {"const":"function_call"},  // 414
  {"type":"object","properties":{"arguments":0,"async":120,"call_id":0,"caller":97,"created_by":0,"id":0,"name":0,"namespace":0,"status":52,"type":414},"required":["arguments","call_id","id","name","status","type"],"additionalProperties":false},  // 415
  {"anyOf":[2,107,286,287]},  // 416
  {"anyOf":[2,107,289,290]},  // 417
  {"const":"input"},  // 418
  {"const":"output"},  // 419
  {"enum":["input","output","unknown"]},  // 420
  {"type":"object","properties":{"categories":1,"moderation_stage":420},"required":["categories","moderation_stage"],"additionalProperties":false},  // 421
  {"type":"object","properties":{"code":49,"message":0,"moderation_details":421,"param":49,"type":0},"required":["code","message","param","type"],"additionalProperties":false},  // 422
  {"anyOf":[2,306,307,308]},  // 423
  {"anyOf":[2,105,106,107,186,310,311]},  // 424
  {"anyOf":[2,0,313,314,315]},  // 425
  {"const":"generating"},  // 426
  {"enum":["in_progress","completed","failed","generating"]},  // 427
  {"const":"image_generation_call"},  // 428
  {"type":"object","properties":{"action":416,"background":417,"error":422,"id":0,"output_format":423,"quality":424,"result":49,"revised_prompt":49,"size":425,"status":427,"type":428},"required":["id","result","status","type"],"additionalProperties":false},  // 429
  {"const":"additional_tools"},  // 430
  {"type":"object","properties":{"id":0,"role":411,"tools":327,"type":430},"required":["id","role","tools","type"],"additionalProperties":false},  // 431
  {"const":"none"},  // 432
  {"const":"minimal"},  // 433
  {"anyOf":[2,105,106,186,310,311,432,433]},  // 434
  {"type":"object","properties":{"effort":434},"required":[],"additionalProperties":false},  // 435
  {"const":"json_schema"},  // 436
  {"type":"object","properties":{"description":0,"name":0,"schema":140,"strict":142,"type":436},"required":["name","schema","type"],"additionalProperties":false},  // 437
  {"anyOf":[241,437]},  // 438
  {"type":"object","properties":{"format":438},"required":["format"],"additionalProperties":false},  // 439
  {"const":"configuration_update"},  // 440
  {"type":"object","properties":{"id":0,"reasoning":435,"text":439,"type":440},"required":["id","type"],"additionalProperties":false},  // 441
  {"type":"object","properties":{"call_id":0,"code":0,"fingerprint":0,"id":0,"type":95},"required":["call_id","code","fingerprint","id","type"],"additionalProperties":false},  // 442
  {"enum":["completed","incomplete"]},  // 443
  {"const":"program_output"},  // 444
  {"type":"object","properties":{"call_id":0,"id":0,"result":0,"status":443,"type":444},"required":["call_id","id","result","status","type"],"additionalProperties":false},  // 445
  {"const":"exec"},  // 446
  {"type":"object","properties":{"command":1,"env":272,"timeout_ms":332,"type":446,"user":49,"working_directory":49},"required":["command","env","type"],"additionalProperties":false},  // 447
  {"const":"local_shell_call"},  // 448
  {"type":"object","properties":{"action":447,"call_id":0,"id":0,"status":52,"type":448},"required":["action","call_id","id","status","type"],"additionalProperties":false},  // 449
  {"anyOf":[2,12,13,14]},  // 450
  {"const":"local_shell_call_output"},  // 451
  {"type":"string","minLength":1},  // 452
  {"type":"object","properties":{"id":0,"output":0,"status":450,"type":451,"call_id":452},"required":["id","output","type","call_id"],"additionalProperties":false},  // 453
  {"type":"object","properties":{"annotations":130,"description":49,"input_schema":130,"name":0},"required":["input_schema","name"],"additionalProperties":false},  // 454
  {"type":"array","items":454},  // 455
  {"const":"mcp_list_tools"},  // 456
  {"type":"object","properties":{"error":49,"id":0,"server_label":0,"tools":455,"type":456},"required":["id","server_label","tools","type"],"additionalProperties":false},  // 457
  {"const":"mcp_approval_request"},  // 458
  {"type":"object","properties":{"arguments":0,"id":0,"name":0,"server_label":0,"type":458},"required":["arguments","id","name","server_label","type"],"additionalProperties":false},  // 459
  {"const":"mcp_approval_response"},  // 460
  {"type":"object","properties":{"approval_request_id":0,"approve":180,"id":0,"reason":49,"type":460,"request_id":0},"required":["approval_request_id","approve","id","type","request_id"],"additionalProperties":false},  // 461
  {"const":"mcp_protocol_error"},  // 462
  {"type":"object","properties":{"code":3,"message":0,"type":462},"required":["code","message","type"],"additionalProperties":false},  // 463
  {"const":"mcp_tool_execution_error"},  // 464
  {"type":"object","properties":{"content":130,"type":464},"required":["content","type"],"additionalProperties":false},  // 465
  {"const":"http_error"},  // 466
  {"type":"object","properties":{"code":3,"message":0,"type":466},"required":["code","message","type"],"additionalProperties":false},  // 467
  {"anyOf":[2,463,465,467]},  // 468
  {"const":"calling"},  // 469
  {"enum":["in_progress","completed","incomplete","failed","calling"]},  // 470
  {"const":"mcp_call"},  // 471
  {"type":"object","properties":{"approval_request_id":49,"arguments":0,"error":468,"id":0,"name":0,"output":49,"server_label":0,"status":470,"type":471},"required":["arguments","id","name","server_label","type"],"additionalProperties":false},  // 472
  {"anyOf":[393,395]},  // 473
  {"type":"array","items":473},  // 474
  {"type":"object","properties":{"content":474,"id":0,"phase":402,"role":404,"status":52,"type":412},"required":["content","id","role","status","type"],"additionalProperties":false},  // 475
  {"type":"object","properties":{"arguments":0,"async":120,"call_id":0,"caller":97,"id":0,"name":0,"namespace":0,"status":52,"type":414},"required":["arguments","call_id","name","type"],"additionalProperties":false},  // 476
  {"anyOf":[468,0]},  // 477
  {"type":"object","properties":{"approval_request_id":49,"arguments":0,"error":477,"id":0,"name":0,"output":49,"server_label":0,"status":470,"type":471},"required":["arguments","id","name","server_label","type"],"additionalProperties":false},  // 478
  {"type":"object","properties":{"call_id":0,"caller":97,"created_by":0,"id":0,"output":117,"status":52,"type":118},"required":["call_id","id","output","status","type"],"additionalProperties":false},  // 479
  {"enum":["user","assistant","system","developer"]},  // 480
  {"type":"object","properties":{"content":117,"phase":402,"role":480,"type":412},"required":["content","role"],"additionalProperties":false},  // 481
  {"enum":["user","system","developer"]},  // 482
  {"type":"object","properties":{"content":116,"role":482,"status":52,"type":412},"required":["content","role"],"additionalProperties":false},  // 483
  {"type":"string","pattern":"^[A-Za-z0-9_-]{1,128}(?![\\s\\S])"},  // 484
  {"type":"object","properties":{"content":116,"role":482,"status":52,"type":412,"id":484,"phase":2},"required":["type","id","role","content","status"],"additionalProperties":false},  // 485
  {"anyOf":[19,54,73,81,92,119,122,124,129,135,329,331,337,346,356,359,413,415,429,431,441,442,445,449,453,457,459,461,472]},  // 486
  {"allOf":[485,486]},  // 487
  {"enum":["input_text","input_image","input_file"]},  // 488
  {"properties":{"type":488}},  // 489
  {"type":"array","minItems":1,"items":489},  // 490
  {"allOf":[116,490]},  // 491
  {"type":"object","properties":{"content":491,"role":404,"status":52,"type":412,"id":484,"phase":402},"required":["type","id","role","content","status"],"additionalProperties":false},  // 492
  {"allOf":[492,486]},  // 493
  {"anyOf":[481,483,475,487,493]},  // 494
  {"type":"object","properties":{"file_id":0,"filename":0,"index":3,"type":364},"required":["file_id","filename","index","type"],"additionalProperties":false},  // 495
  {"type":"object","properties":{"end_index":3,"start_index":3,"title":0,"type":368,"url":0},"required":["end_index","start_index","title","type","url"],"additionalProperties":false},  // 496
  {"type":"object","properties":{"container_id":0,"end_index":3,"file_id":0,"filename":0,"start_index":3,"type":376},"required":["container_id","end_index","file_id","filename","start_index","type"],"additionalProperties":false},  // 497
  {"type":"object","properties":{"file_id":0,"index":3,"type":378},"required":["file_id","index","type"],"additionalProperties":false},  // 498
  {"anyOf":[495,496,497,498]},  // 499
  {"type":"array","items":499},  // 500
  {"type":"object","properties":{"bytes":382,"logprob":3,"token":0},"required":["bytes","logprob","token"],"additionalProperties":false},  // 501
  {"type":"array","items":501},  // 502
  {"type":"object","properties":{"bytes":382,"logprob":3,"token":0,"top_logprobs":502},"required":["bytes","logprob","token","top_logprobs"],"additionalProperties":false},  // 503
  {"type":"array","items":503},  // 504
  {"type":"object","properties":{"annotations":500,"logprobs":504,"text":0,"type":392},"required":["annotations","text","type"],"additionalProperties":false},  // 505
  {"anyOf":[505,395]},  // 506
  {"type":"array","items":506},  // 507
  {"type":"object","properties":{"content":507,"id":0,"phase":402,"role":404,"status":52,"type":412},"required":["content","id","role","status","type"],"additionalProperties":false},  // 508
  {"anyOf":[2,102]},  // 509
  {"type":"object","properties":{"prompt_cache_breakpoint":509,"text":0,"type":103},"required":["text","type"],"additionalProperties":false},  // 510
  {"anyOf":[2,105,106,107,108]},  // 511
  {"type":"object","properties":{"detail":511,"file_id":49,"image_url":49,"prompt_cache_breakpoint":509,"type":110},"required":["type"],"additionalProperties":false},  // 512
  {"type":"object","properties":{"detail":112,"file_data":49,"file_id":49,"file_url":49,"filename":49,"prompt_cache_breakpoint":509,"type":113},"required":["type"],"additionalProperties":false},  // 513
  {"anyOf":[510,512,513]},  // 514
  {"type":"array","items":514},  // 515
  {"anyOf":[0,515]},  // 516
  {"const":"spawn_agent"},  // 517
  {"const":"interrupt_agent"},  // 518
  {"const":"list_agents"},  // 519
  {"const":"send_message"},  // 520
  {"const":"followup_task"},  // 521
  {"const":"wait_agent"},  // 522
  {"enum":["spawn_agent","interrupt_agent","list_agents","send_message","followup_task","wait_agent"]},  // 523
  {"type":"object","properties":{"agent_name":0},"required":["agent_name"],"additionalProperties":false},  // 524
  {"anyOf":[2,524]},  // 525
  {"const":"multi_agent_call"},  // 526
  {"type":"object","properties":{"action":523,"agent":525,"arguments":0,"call_id":0,"id":49,"type":526},"required":["action","arguments","call_id","type"],"additionalProperties":false},  // 527
  {"required":["id"],"properties":{"id":484}},  // 528
  {"allOf":[527,528]},  // 529
  {"anyOf":[365,371,377]},  // 530
  {"type":"array","items":530},  // 531
  {"type":"object","properties":{"annotations":531,"text":0,"type":392},"required":["text","type"],"additionalProperties":false},  // 532
  {"type":"array","items":532},  // 533
  {"const":"multi_agent_call_output"},  // 534
  {"type":"object","properties":{"action":523,"agent":525,"call_id":0,"id":49,"output":533,"type":534},"required":["action","call_id","output","type"],"additionalProperties":false},  // 535
  {"allOf":[535,528]},  // 536
  {"type":"object","properties":{"agent":525,"content":474,"id":0,"phase":402,"role":404,"status":52,"type":412},"required":["content","id","role","status","type"],"additionalProperties":false},  // 537
  {"allOf":[537,528]},  // 538
  {"type":"object","properties":{"commands":1,"max_output_length":332,"timeout_ms":332},"required":["commands"],"additionalProperties":false},  // 539
  {"anyOf":[2,234,236]},  // 540
  {"type":"object","properties":{"action":539,"call_id":0,"caller":97,"environment":540,"id":49,"status":450,"type":336},"required":["action","call_id","type"],"additionalProperties":false},  // 541
  {"type":"object","properties":{"outcome":342,"stderr":0,"stdout":0},"required":["outcome","stderr","stdout"],"additionalProperties":false},  // 542
  {"type":"array","items":542},  // 543
  {"type":"object","properties":{"call_id":0,"caller":97,"id":49,"max_output_length":332,"output":543,"status":450,"type":345},"required":["call_id","output","type"],"additionalProperties":false},  // 544
  {"type":"object","properties":{"id":0,"output":0,"status":450,"type":451,"call_id":452},"required":["id","output","type"],"additionalProperties":false},  // 545
  {"type":"object","properties":{"call_id":0,"caller":97,"id":49,"operation":353,"status":354,"type":355},"required":["call_id","operation","status","type"],"additionalProperties":false},  // 546
  {"type":"object","properties":{"call_id":0,"caller":97,"id":49,"output":49,"status":357,"type":358},"required":["call_id","status","type"],"additionalProperties":false},  // 547
  {"anyOf":[2,51]},  // 548
  {"type":"object","properties":{"acknowledged_safety_checks":548,"call_id":0,"id":49,"output":126,"status":450,"type":128},"required":["call_id","output","type"],"additionalProperties":false},  // 549
  {"type":"object","properties":{"action":333,"call_id":0,"caller":97,"created_by":0,"environment":540,"id":0,"status":52,"type":336},"required":["action","call_id","environment","id","status","type"],"additionalProperties":false},  // 550
];
// END generated conversation shapes

// This graph is static and acyclic. Tool-supplied schemas are data.
function conversationShape(value, index) {
  const node = conversationNodes[index];
  if (Object.hasOwn(node, 'const')) return value === node.const;
  if (node.enum && !node.enum.includes(value)) return false;
  if (node.anyOf && !node.anyOf.some(i => conversationShape(value, i))) return false;
  if (node.allOf && !node.allOf.every(i => conversationShape(value, i))) return false;
  if (node.if != null && conversationShape(value, node.if)) return conversationShape(value, node.then);
  if (node.type != null) {
    const kind = value === null ? 'null' : Array.isArray(value) ? 'array' : typeof value;
    if (kind !== node.type && !(node.type === 'integer' && Number.isInteger(value))) return false;
  }
  if (object(value) && (node.required || node.properties || Object.hasOwn(node, 'additionalProperties'))) {
    if (node.required?.some(k => !Object.hasOwn(value, k))) return false;
    const props = node.properties ?? {};
    if (Object.hasOwn(props, 'type') && Object.hasOwn(value, 'type') &&
        !conversationShape(value.type, props.type)) return false;
    for (const key of Object.keys(value)) {
      if (key === 'type' && Object.hasOwn(props, key)) continue;
      const rule = Object.hasOwn(props, key) ? props[key] : node.additionalProperties;
      if (rule === false || (rule != null && !conversationShape(value[key], rule))) return false;
    }
  } else if (Array.isArray(value)) {
    if (value.length < (node.minItems ?? 0) || value.length > (node.maxItems ?? Infinity)) return false;
    if (node.items != null && !value.every(v => conversationShape(v, node.items))) return false;
    if (node.uniqueItems && new Set(value).size !== value.length) return false;
    if (node.contains != null && !value.some(v => conversationShape(v, node.contains))) return false;
  } else if (typeof value === 'string') {
    if (node.minLength === 1 && !value) return false;
    const limit = node['x-q4t-max-utf8-bytes'];
    if (limit != null && (value.length > limit || /[\uD800-\uDFFF]/u.test(value) ||
        Buffer.byteLength(value) > limit)) return false;
    if (node.pattern && !new RegExp(node.pattern, 'u').test(value)) return false;
  } else if (typeof value === 'number') {
    return Number.isFinite(value) && value >= (node.minimum ?? -Infinity) && value <= (node.maximum ?? Infinity);
  }
  return true;
}

function referenceData(value, image) {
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

function referenceMedia(part, mask, functionInput = false) {
  const supplied = k => Object.hasOwn(part, k) && !(functionInput && part[k] === null);
  const image = part.type === 'input_image';
  const fields = image ? ['image_url','file_id'] : ['file_data','file_id','file_url'];
  const allowed = [...fields, 'type', 'detail', 'prompt_cache_breakpoint'];
  if (!image) allowed.push('filename');
  if (Object.keys(part).some(k => !allowed.includes(k))) return false;
  if (image) {
    if ((!functionInput || Object.hasOwn(part, 'detail')) &&
        !['auto','low','high','original'].includes(part.detail)) return false;
  } else {
    if (Object.hasOwn(part, 'detail') && !['auto','high','low'].includes(part.detail)) return false;
    if (supplied('filename') && (!shortText(part.filename, 1024) ||
        /[\x00-\x1f\x7f]/.test(part.filename))) return false;
    if (['file_data','file_url'].some(k => supplied(k) && typeof part[k] !== 'string')) return false;
  }
  if (image && mask && part.file_id == null) return part.image_url === null;
  return referenceSource(part, fields, image);
}

function referenceSource(part, fields, image) {
  const selected = fields.filter(k => part[k] != null);
  if (selected.length !== 1) return false;
  const value = part[selected[0]];
  if (typeof value !== 'string') return false;
  if (selected[0] === 'file_id') return /^[A-Za-z0-9_-]{1,128}$/.test(value);
  if (selected[0] === 'file_url' || (image && /^https?:\/\//.test(value))) {
    const authority = /^https?:\/\/([^/?#]+)/.exec(value);
    return !!authority && !authority[1].includes('@') && value.length <= 8192 &&
      shortText(value, 8192) && !/[\x00-\x20\x7f\\]/.test(value);
  }
  return referenceData(value, image);
}

// Unlike generated Response.output, compact windows also contain retained
// inputs. Validate the original shapes without turning a file into a redacted
// receipt or adding internal lifecycle fields to the next request.
function compactAnnotations(parts, id) {
  const messages = new Messages(false);
  for (const part of parts) {
    if (!part.annotations?.length) continue;
    const length = codePoints(part.text);
    for (const ref of part.annotations) messages.annotation(ref, id, length);
  }
}

function compactItem(item, id, multiAgent) {
  const {type, status} = item;
  if (type === 'multi_agent_call' || type === 'multi_agent_call_output' ||
      (type === 'message' && Object.hasOwn(item, 'agent'))) {
    if (!multiAgent || !conversationShape(item, compactAgentShapes[type])) return false;
    if (type === 'multi_agent_call') jsonObject(item.arguments, id, 'compact agent arguments', false);
    else if (type === 'multi_agent_call_output') compactAnnotations(item.output, id);
    else {
      if (!item.content.length) return false;
      compactAnnotations(item.content, id);
    }
    return true;
  }
  if (!Object.hasOwn(conversationShapes, type) || Object.hasOwn(item, 'created_by') ||
      (type !== 'compaction' && item.encrypted_content != null)) return false;
  let view = item;
  if (type === 'custom_tool_call' || type === 'custom_tool_call_output') {
    if (Object.hasOwn(item, 'status')) {
      if (!['completed', 'in_progress', 'incomplete'].includes(status)) return false;
      view = {...item};
      delete view.status;
    }
  } else if (type === 'mcp_call' && typeof item.error === 'string') {
    if (status !== 'failed') return false;
    jsonObject(item.error, id, 'compact MCP error', false);
    view = {...item, error:JSON.parse(item.error)};
  } else if (type === 'mcp_approval_response') {
    view = {request_id:item.approval_request_id, ...item};
    if (view.request_id !== view.approval_request_id) return false;
  } else if (type === 'local_shell_call_output' && !Object.hasOwn(item, 'call_id')) {
    // A compact input can retain its historical ID alone. The read schema
    // expects the resolved field. Check a copy and keep the original intact.
    view = {...item, call_id:item.id};
  }
  if (!conversationShape(view, conversationShapes[type])) return false;
  if (type === 'shell_call_output' && item.output.some(row => Object.hasOwn(row, 'created_by'))) return false;
  if (type === 'function_call') jsonObject(item.arguments, id, 'compact function arguments', false);
  if (callTypes.includes(type) && (!toolName(item.name) ||
      (item.namespace != null && !toolName(item.namespace)))) return false;
  if (type === 'additional_tools' && item.role !== 'developer') return false;
  if (!['message', 'function_call_output', 'custom_tool_call_output'].includes(type)) return true;
  const parts = type === 'message' ? item.content : item.output;
  if (typeof parts === 'string') return true;
  if (type === 'message') {
    if (!['system','developer','assistant','user'].includes(item.role)) return false;
    if (item.phase != null && item.role !== 'assistant') return false;
    const generated = part => ['output_text','refusal'].includes(part.type);
    if (!parts.length) return false;
    if (parts.some(generated)) {
      if (item.role !== 'assistant' || !parts.every(generated)) return false;
      compactAnnotations(parts, id);
      return true;
    }
  }
  return parts.every(part => part.type === 'input_text' ||
    (['input_image','input_file'].includes(part.type) && referenceMedia(part, false)));
}

function compactHistory(items, id, archive, multiAgent) {
  const ids = new Set(), used = new Set(), calls = new Map(), parents = new Set();
  const searches = new Set(), searchIds = new Set(), localAliases = new Map();
  let server = 0, customStatus;
  const kinds = [...callTypes, 'program', 'shell_call', 'apply_patch_call', 'local_shell_call', 'multi_agent_call'];
  for (const item of items) {
    if (!object(item) || typeof item.type !== 'string' || typeof item.id !== 'string' ||
        !/^[A-Za-z0-9_-]{1,128}$/.test(item.id) || ids.has(item.id) || !compactItem(item, id, multiAgent)) return false;
    ids.add(item.id);
    const {type, status, execution} = item;
    const call = type === 'local_shell_call_output' && !Object.hasOwn(item, 'call_id')
      ? localAliases.get(item.id) : item.call_id;
    if (type === 'compaction') {
      const prefix = 'q4tc1:'+item.id+':q4t1:';
      if (item !== items.at(-1) || !item.encrypted_content.startsWith(prefix) ||
          item.encrypted_content.length === prefix.length) return false;
      continue;
    }
    if (searchTypes.includes(type)) {
      const start = type === 'tool_search_call';
      if (execution === 'server') {
        if (call !== null) return false;
        if (start) {
          if (status === 'completed') ++server;
        } else if (!server) return false;
        else if (status !== 'in_progress') --server;
      } else if (start) {
        if (!shortText(call, 256) || searchIds.has(call)) return false;
        searchIds.add(call);
        if (status === 'completed') {
          if (used.has(call)) return false;
          used.add(call);
          searches.add(call);
        }
      } else if (!searches.has(call)) return false;
      else if (status !== 'in_progress') searches.delete(call);
      continue;
    }
    const start = kinds.includes(type);
    if (!start && !kinds.some(kind => type === kind+'_output')) continue;
    if (type === 'custom_tool_call' || type === 'custom_tool_call_output') {
      customStatus ??= Object.hasOwn(item, 'status');
      if ((customStatus && !archive) || customStatus !== Object.hasOwn(item, 'status')) return false;
    }
    if (!shortText(call, 256)) return false;
    if (type === 'local_shell_call' || type === 'local_shell_call_output') {
      if (status != null && status !== 'completed') return false;
      if (start) {
        if (localAliases.has(item.id) || localAliases.has(call)) return false;
        localAliases.set(item.id, call);
        localAliases.set(call, call);
      } else if (localAliases.has(item.id) && localAliases.get(item.id) !== call) return false;
    }
    const owner = item.caller?.type === 'program' ? item.caller.caller_id : null;
    if (owner !== null && (!parents.has(owner) || (start && (status ?? 'completed') !== 'completed'))) return false;
    if (['shell_call','shell_call_output','apply_patch_call'].includes(type) && status === 'in_progress') return false;
    if (start) {
      if (used.has(call)) return false;
      used.add(call);
      if (type === 'program') parents.add(call);
      calls.set(call, {item, owner});
    } else {
      const previous = calls.get(call);
      if (!previous || previous.owner !== owner || type !== previous.item.type+'_output') return false;
      if (type === 'multi_agent_call_output' && previous.item.action !== item.action) return false;
      if (type === 'program_output') parents.delete(call);
      if (owner === null && type === 'function_call_output' && ['name','namespace'].some(
        key => Object.hasOwn(item, key) && item[key] !== (previous.item[key] ?? ''))) return false;
      calls.delete(call);
    }
  }
  // Client calls can be pending. Discovery and hosted agents must have returned.
  return !server && !searches.size && ![...calls.values()].some(({item}) => item.type === 'multi_agent_call');
}

function compactSelector(options) {
  if (!object(options) || Object.keys(options).some(k => k !== 'multiAgent') ||
      (Object.hasOwn(options, 'multiAgent') && typeof options.multiAgent !== 'boolean')) {
    throw new TypeError('Expected a boolean multiAgent selector');
  }
  return Object.hasOwn(options, 'multiAgent') && options.multiAgent;
}

/** Read a pending SDK compact request once. Never invoke tools or submit the continuation. */
export async function readCompactWindow(request, options = {}) {
  const multiAgent = compactSelector(options);
  if (typeof request?.asResponse !== 'function') {
    throw new ResponseStreamProtocolError('Expected an unawaited SDK compact request');
  }
  const window = await checkedRecoveryReply(request, undefined, null, {compact:'public'});
  return checkCompactWindow(window, false, multiAgent);
}

/** Inspect a saved HTTP response offline. This does not authorize replay. */
export async function inspectCompactArchive(response, options = {}) {
  const multiAgent = compactSelector(options);
  if (typeof response?.clone !== 'function' || typeof response.headers?.get !== 'function' ||
      response.bodyUsed || response.body?.locked) {
    throw new ResponseStreamProtocolError('Expected an unread archived Fetch response');
  }
  const window = await checkedRecoveryReply({asResponse: () => response},
    undefined, null, {compact:'archive'});
  return checkCompactWindow(window, true, multiAgent);
}

function checkCompactWindow(window, archive, multiAgent) {
  const id = window?.id;
  if (!object(window) || window.object !== 'response.compaction' || typeof id !== 'string' ||
      Object.keys(window).some(k => !['id','object','created_at','output','usage','image'].includes(k)) ||
      (Object.hasOwn(window,'image') && (!object(window.image) || Object.keys(window.image).length !== 1 ||
        !['enabled','disabled'].includes(window.image.context_compression))) ||
      !/^resp_[A-Za-z0-9_-]{1,123}$/.test(id) || !validSequence(window.created_at) ||
      !object(window.usage) || !Array.isArray(window.output) || window.output.length > 4096 ||
      window.output.at(-1)?.type !== 'compaction' || !compactHistory(window.output, id, archive, multiAgent)) {
    throw new ResponseStreamProtocolError('Invalid compact input window', id);
  }
  checkUsage(window, id);
  return window;
}
const screenshotUrl = 'computer_call_output.output.image_url';

function checkReturnedScreenshot(shot, projection, id) {
  const selected = projection?.has(screenshotUrl);
  if (!screenshotSource(shot, !selected) || (projection && !selected && Object.hasOwn(shot, 'image_url')))
    throw new ResponseStreamProtocolError('Invalid historical tool result screenshot',id);
}

function screenshotSource(output, allowHidden = false) {
  // An explicit submission needs a source before the lookup hides its URL.
  if (!object(output) || output.type !== 'computer_screenshot') return false;
  const size = Object.keys(output).length;
  if (allowHidden && size === 1) return true;
  return size === 2 && referenceSource(output, ['image_url','file_id'], true);
}

const writeTools = [...callTypes, 'function_call_output', 'custom_tool_call_output',
  'computer_call', 'computer_call_output',
  'shell_call', 'shell_call_output', 'apply_patch_call', 'apply_patch_call_output',
  'local_shell_call', 'local_shell_call_output',
  'mcp_approval_request', 'mcp_approval_response'];

function writeInferredTargets(rows, inferred, history, resolve = false) {
  // A later implicit result can prove that a second candidate was already
  // pending at an earlier match. Unknown fields match wildcards but need
  // not match an explicit selector.
  const pending = new Map(history);
  const seen = new Set(history.keys());
  // PendingFunctions checks consistency only up to the last inference.
  const last = Math.max(...inferred.keys());
  for (let i = 0; i <= last; i++) {
    const row = rows[i];
    let key = row.call_id;
    if (!key && !(resolve && inferred.has(i))) continue;
    const owner = row.caller?.caller_id;
    if (callTypes.includes(row.type)) {
      if (seen.has(key)) return false;
      seen.add(key);
      if (row.type === 'function_call' && (row.status ?? 'completed') === 'completed' &&
          owner !== '' && row.name) {
        pending.set(key, row);
      }
    } else if (row.type === 'function_call_output') {
      if (inferred.has(i)) {
        const matches = [...pending.values()].filter(call => {
          const space = call.type === 'function_call' ? (call.namespace ?? '') : call.namespace;
          return call.caller?.caller_id === owner && (row.name == null || row.name === call.name) &&
            (row.namespace == null || row.namespace === space);
        });
        if (resolve && matches.length === 1) key = row.call_id = matches[0].call_id;
        if (owner === '' || row.name === '' || matches.length !== 1 || matches[0].call_id !== key) return false;
      }
      if (pending.has(key) && pending.get(key).caller?.caller_id !== owner) return false;
      pending.delete(key);
    }
  }
  return true;
}

function writeToolPairs(rows, sources) {
  // Explicit outputs can precede calls. Existing items can restore an
  // original target. Only a fresh, implicit output proves a pending call.
  const calls = new Map(), history = new Map();
  const seen = new Set(), inferred = new Set();
  for (const [i, row] of rows.entries()) {
    if (callTypes.includes(row.type)) {
      seen.add(row.call_id);
      if (row.caller?.type !== 'program') {
        calls.set(row.call_id, calls.has(row.call_id) ? null : row);
      }
    } else if (sources && row.type === 'function_call_output' &&
        sources[i].id == null && sources[i].call_id == null) {
      inferred.add(i);
      if (!seen.has(row.call_id)) history.set(row.call_id, row);
    }
  }
  if (inferred.size && !writeInferredTargets(rows, inferred, history)) return false;
  for (const row of rows) {
    if (!['function_call_output', 'custom_tool_call_output'].includes(row.type)) continue;
    // A proven off-page direct call cannot bind twice. Public program
    // fragments do not establish private invocation-time bindings.
    const old = history.get(row.call_id);
    if (old && old.caller?.type !== 'program' && (calls.has(row.call_id) || row.id !== old.id)) return false;
    if (!calls.has(row.call_id)) continue;  // Archival fragment.
    const call = calls.get(row.call_id);
    if (!call || row.type !== call.type + '_output' || row.caller?.type === 'program' ||
        ['name','namespace'].some(k => Object.hasOwn(row, k) && row[k] !== (call[k] ?? ''))) return false;
    calls.set(row.call_id, null);  // Ambiguous and already answered IDs cannot bind.
  }
  return true;
}

function responseReference(item) {
  if (item.type === 'shell_call') return conversationShape(item,storedShellShape);
  if (item.type !== 'function_call_output') return writeReference(item,new Set());
  // Responses input parts and direct conversation appends have different
  // media rules. Keep the shared envelope checks on a private copy.
  return writeReference({...item,output:''},new Set()) && conversationShape(item.output,functionResultShape) &&
    validResultMedia(item.output,true);
}

function writeReference(item, includes) {
  if (!Object.hasOwn(conversationShapes, item.type) ||
      !conversationShape(item, conversationShapes[item.type])) return false;
  // Receipt-specific invariants beyond the generic SDK shapes.
  if (['web_search_call','computer_call'].includes(item.type)) return storedToolJson(item);
  if (item.type === 'computer_call_output')
    return storedToolJson(item) && screenshotSource(item.output, !includes.has(screenshotUrl));
  if (item.type === 'mcp_approval_response') return item.request_id === item.approval_request_id;
  if (item.type === 'function_call_output' && !Object.hasOwn(item, 'call_id')) return false;
  if (!['message','function_call_output','custom_tool_call_output'].includes(item.type)) return true;
  const parts = item.type === 'message' ? item.content : item.output;
  if (typeof parts === 'string') return true;
  const mask = item.type === 'message' && !includes.has('message.input_image.image_url');
  return parts.every(part => !['input_image','input_file'].includes(part.type) || referenceMedia(part, mask));
}

function sameWriteItem(item, expected) {
  if (searchTypes.includes(item.type) || ['additional_tools','mcp_list_tools','computer_call'].includes(item.type)) {
    return sameDeclaration(item, expected);
  }
  return isDeepStrictEqual(item, expected);
}

function writeItemMatches(item, source, includes, sealed) {
  const kind = source.type || (Object.hasOwn(source, 'role') ? 'message' : 'item_reference');
  if ((kind === 'item_reference' || item.type === 'web_search_call' || writeTools.includes(item.type)) &&
      !writeReference(item, includes)) return false;
  if (kind === 'item_reference') {
    // A reference only binds the ID. The public view must still be redacted.
    const visible = { ...item };
    return (source.type == null || source.type === 'item_reference') &&
      Object.keys(source).every(k => k === 'id' || k === 'type') &&
      item.id === source.id && writeProjection(visible, includes) && isDeepStrictEqual(item, visible);
  }
  if (kind === 'compaction_trigger') {
    return item.type === 'compaction' && typeof item.encrypted_content === 'string' &&
      item.encrypted_content.startsWith('q4tc1:' + item.id + ':q4t1:');
  }
  if (item.type !== kind) return false;
  // Match CanonicalItem followed by ProjectStoredItem without mutating the SDK request.
  const expected = { ...source, type: kind, id: source.id ?? item.id };
  if (['message', 'function_call', 'function_call_output', 'computer_call_output',
    'tool_search_call', 'tool_search_output', 'shell_call', 'shell_call_output'].includes(kind)) {
    expected.status ??= 'completed';
  }
  if (kind === 'message') {
    // Check the original form before defaults. Older short messages can
    // have phases that are no longer accepted on new writes.
    // Exact historical outputs predate the metadata bounds. Require the
    // old SDK shape on both sides and compare the projection below.
    if (!(conversationShape(source, appendMessageShape) && writeReference(item, includes)) &&
        !(conversationShape(source, legacyReceiptMessage) && conversationShape(item, legacyReceiptMessage))) {
      return false;
    }
    const parts = expected.content;
    // Hiding image URLs could erase evidence of a second source.
    if (!includes.has('message.input_image.image_url') && Array.isArray(parts) &&
        parts.some(p => p.type === 'input_image' && !referenceMedia(p, false))) return false;
  }
  if (kind === 'function_call_output') {
    for (const key of ['name', 'namespace']) if (expected[key] == null) delete expected[key];
    if (expected.call_id == null) {
      if (!item.call_id) return false;  // The public shape already requires a string.
      expected.call_id = item.call_id;
    }
  } else if (kind === 'tool_search_call' || kind === 'tool_search_output') {
    expected.execution ??= 'client';
    expected.call_id ??= null;
  } else if (kind === 'shell_call') {
    if (!object(source.action)) return false;
    expected.environment ??= null;
    expected.action = { max_output_length: null, timeout_ms: null, ...source.action };
  } else if (kind === 'shell_call_output') {
    expected.max_output_length ??= null;
  } else if (kind === 'mcp_approval_response') {
    if (!Object.hasOwn(expected, 'request_id')) expected.request_id = source.approval_request_id;
  } else if (kind === 'mcp_call' && sealed && source.status === 'failed' &&
      typeof source.error === 'string' && object(item.error)) {
    jsonObject(source.error, null, 'MCP receipt', false);
    expected.error = JSON.parse(source.error);
  } else if (kind === 'computer_call') {
    if (source.id == null) return false;
  } else if (kind === 'computer_call_output') {
    // Only the public historical view includes failed and created_by.
    if (Object.hasOwn(source, 'created_by') || source.status === 'failed' ||
        !screenshotSource(source.output)) return false;
    if (expected.acknowledged_safety_checks == null) delete expected.acknowledged_safety_checks;
  } else if (kind === 'local_shell_call_output' && !Object.hasOwn(source, 'call_id')) {
    // An explicit stored ID can restore a different historical target.
    if (typeof item.call_id !== 'string' || !item.call_id) return false;
    expected.call_id = source.id != null ? item.call_id : item.id;
  } else if (source.id != null && ['code_interpreter_call', 'web_search_call'].includes(kind)) {
    // A saved item can restore logs or web images absent from the input.
    const field = kind === 'code_interpreter_call' ? 'outputs' : 'results';
    if (source[field] == null && Object.hasOwn(item, field)) {
      if (item[field] != null && !Array.isArray(item[field])) return false;
      expected[field] = item[field];
    }
  }
  return writeProjection(expected, includes) && sameWriteItem(item, expected);
}

function storedToolJson(value, local = false) {
  if (typeof value === 'string') return !/[\uD800-\uDFFF]/u.test(value);
  // Search arguments, schemas and environment maps can contain arbitrary keys.
  if (local && JSON.isRawJSON?.(value)) {
    const token = value.rawJSON;
    return token.length <= 16384 && /^[-0-9]/.test(token) && Number.isFinite(Number(token));
  }
  if (object(value)) return Object.getPrototypeOf(value) === Object.prototype &&
    Object.entries(value).every(([k, v]) => storedToolJson(k) && storedToolJson(v, local));
  if (typeof value === 'number') return Number.isFinite(value);
  if (Array.isArray(value)) {
    // JSON arrays have neither extra named fields nor gaps.
    if (Object.keys(value).length !== value.length) return false;
    for (let i = 0; i < value.length; i++) {
      if (!Object.hasOwn(value, i) || !storedToolJson(value[i], local)) return false;
    }
  }
  return value === null || typeof value === 'boolean' || Array.isArray(value);
}

function writeOriginalTools(append, items, originals, includes) {
  const saved = new Map();
  if (originals == null) return saved;
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid original tool items for append lookup'); };
  if (!append || !Array.isArray(originals) || !originals.length || originals.length > items.length) invalid();
  // Keep the original caller's records off the wire and stable across await.
  for (const item of originals) {
    let row;
    try {
      row = structuredClone(item);
      if (!object(row) || !storedToolJson(row)) invalid();
    } catch { invalid(); }
    const discovery = searchTypes.includes(row.type) || row.type === 'additional_tools';
    if ((!discovery && !writeTools.includes(row.type)) ||
        typeof row.id !== 'string' || !/^[A-Za-z0-9_-]{1,128}$/.test(row.id) || saved.has(row.id) ||
        !writeReference(row, includes)) invalid();
    if (discovery) {
      // Storage allows fragments and nullable search IDs. Never accept
      // embedded private fields in an already public declaration.
      const visible = { ...row };
      if (!writeProjection(visible, includes) || !isDeepStrictEqual(row, visible)) invalid();
    } else if (row.type === 'mcp_approval_response') {
      if (!row.approval_request_id) invalid();
    } else if (!['mcp_approval_request','computer_call','computer_call_output'].includes(row.type) &&
               !row.call_id) invalid();
    const matches = items.filter(source => source.id === row.id);
    if (matches.length !== 1) invalid();
    const [source] = matches;
    // Compare the caller's full original before masking a saved URL.
    const compare = row.type === 'computer_call_output' && Object.hasOwn(row.output, 'image_url')
      ? new Set([...includes, screenshotUrl]) : includes;
    if (source.type == null || source.type === 'item_reference') {
      if (Object.keys(source).some(k => !['type', 'id'].includes(k))) invalid();
    } else if (source.type !== row.type || !writeItemMatches(row, source, compare, false)) invalid();
    if (row.type === 'computer_call_output' && !writeProjection(row, includes)) invalid();
    saved.set(row.id, row);
  }
  if (!writeToolPairs([...saved.values()])) invalid();
  return saved;
}

function savedMessage(row, includes) {
  if (!object(row) || row.type !== 'message' || typeof row.id !== 'string' ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(row.id) || !storedToolJson(row)) return false;
  if (conversationShape(row, legacyReceiptMessage)) {
    // A public output always carries a logprobs array, even when hidden.
    return row.content.every(p => p.type !== 'output_text' || Array.isArray(p.logprobs));
  }
  if (!conversationShape(row, conversationShapes.message) ||
      !['assistant', 'user', 'developer', 'system'].includes(row.role)) return false;
  return row.content.every(part => {
    if (part.type === 'input_text') return true;
    const masked = !includes.has('message.input_image.image_url') && part.image_url == null;
    return ['input_image', 'input_file'].includes(part.type) && referenceMedia(part, masked);
  });
}

function writeOriginalMessages(append, items, originals, includes, saved) {
  if (originals == null) return;
  const invalid = () => { throw new ResponseStreamProtocolError('Invalid original message items for append lookup'); };
  if (!append || !Array.isArray(originals) || !originals.length ||
      originals.length > items.length - saved.size || Object.keys(originals).length !== originals.length) invalid();
  for (let i = 0; i < originals.length; i++) {
    if (!Object.hasOwn(originals, i)) invalid();
    let row;
    try {
      row = structuredClone(originals[i]);
      if (!savedMessage(row, includes)) invalid();
    } catch { invalid(); }
    const matches = items.filter(source => source.id === row.id);
    if (matches.length !== 1 || saved.has(row.id)) invalid();
    const [source] = matches;
    if ((source.type != null && source.type !== 'item_reference') ||
        Object.keys(source).some(k => !['type', 'id'].includes(k))) invalid();
    // Keep the expected projection off the wire and stable across await.
    if (!writeProjection(row, includes)) invalid();
    saved.set(row.id, row);
  }
}

async function writeReceipt(reply, { route, identifier, original, includes, saved }) {
  const invalid = () => { throw new ResponseStreamProtocolError('Stored write receipt differs from operation'); };
  if (!object(reply)) invalid();
  if (route === writeItem + '/items') {
    if (reply.object !== 'list' || reply.has_more !== false || !Array.isArray(reply.data) ||
        reply.data.length !== original.items.length) invalid();
    const ids = [];
    const lastSeal = original.items.findLastIndex(src => src.type === 'compaction' && src.encrypted_content);
    for (const [i, row] of reply.data.entries()) {
      if (!object(row) || typeof row.id !== 'string' || !/^[A-Za-z0-9_-]{1,128}$/.test(row.id) ||
          ids.includes(row.id) || !shortText(row.type, 128)) invalid();
      const retained = saved.get(row.id);
      if (retained && !sameWriteItem(row, retained)) invalid();
      if (retained?.type === 'message') {
        // The preflight bound a unique reference. Bind its position too.
        if (original.items[i].id !== row.id) invalid();
      } else if (!writeItemMatches(row, original.items[i], includes, i < lastSeal)) invalid();
      ids.push(row.id);
    }
    if (!writeToolPairs(reply.data, original.items) || reply.first_id !== (ids[0] ?? '') ||
        reply.last_id !== (ids.at(-1) ?? '')) invalid();
  } else {
    const chat = route === writeChat;
    const metadata = original.metadata ?? (chat ? null : {});
    if (reply.object !== (chat ? 'chat.completion' : 'conversation') ||
        !validSequence(reply[chat ? 'created' : 'created_at']) ||
        !Object.hasOwn(reply, 'metadata') || !isDeepStrictEqual(reply.metadata, metadata) ||
        (identifier !== undefined ? reply.id !== identifier
          : typeof reply.id !== 'string' || !/^conv_[A-Za-z0-9_-]{1,123}$/.test(reply.id))) invalid();
    if (chat) {
      const reader = await import('../examples/js/chat_client.mjs');
      try {
        // Preserve the saved arguments without authorizing their execution.
        reader.parseCompletion(reply, { preserveToolArguments: true });
      } catch (error) {
        if (!(error instanceof reader.ProtocolError || error instanceof reader.RemoteError)) throw error;
        invalid();
      }
    }
  }
  return reply;
}

/** One keyed lookup of a conversation write or stored Chat metadata update. Return JSON. */
export async function recoverStoredWrite(client, target, request,
  { key, capabilities, signal, storedToolItems, storedMessageItems } = {}) {
  const checks = writeLookup(target, request, key, capabilities, storedToolItems, storedMessageItems);
  const [path, query] = target.slice(3).split('?');
  let lookup = client;
  if (query || typeof client.buildURL === 'function') {
    // Inspect the SDK's final URL even for queryless targets. Defaults
    // can otherwise change the receipt identity. Append validated selectors
    // verbatim on a private copy to preserve repetitions and escaping.
    lookup = client.withOptions?.(requestCopyOptions(client));
    if (lookup === client || typeof lookup?.buildURL !== 'function') {
      throw new ResponseStreamProtocolError('Cannot preserve the stored write query');
    }
    const build = lookup.buildURL.bind(lookup);
    lookup.buildURL = (route, ...args) => {
      const base = build(route, ...args);
      if (route !== path || /[?#]/.test(base)) {
        throw new ResponseStreamProtocolError('Unexpected SDK query on stored write lookup');
      }
      return query ? base + '?' + query : base;
    };
  }
  if (lookup === client) lookup = operationClient(client);
  else guardOperationHeaders(lookup);
  const reply = await checkedRecoveryReply(lookup.post(path, {
    headers: { 'Idempotency-Key': key }, ...recoveryOptions(lookup, signal),
    body: { ...checks.original, q4t_replay_only: true },
  }), undefined, null, {writeReceipt:true});
  return writeReceipt(reply, checks);
}

function knownResponse(client, request, { responseId, multiAgent = false, beta, pending,
  toolHistory, mcpApprovalRequests, legacyQueue, promptVersion, signal }, cursor) {
  requireStoredId(responseId);
  if (typeof multiAgent !== 'boolean') {
    throw new ResponseStreamProtocolError('Invalid stored response selectors', responseId);
  }
  const checks = storedChecks(storedRequest(request, responseId), responseId, toolHistory,
    mcpApprovalRequests, legacyQueue, promptVersion, multiAgent, cursor);
  bindPoll(checks, beta, multiAgent, pending, cursor);
  const options = recoveryOptions(client, signal, responseId);
  options.headers = { 'OpenAI-Beta': multiAgent ? 'responses_multi_agent=v1' : null };
  return { checks, options };
}

function retrieval(client, request, params, cursor) {
  const { checks, options } = knownResponse(client, request, params, cursor);
  const { responseId } = checks;
  const { retrievalInclude = [] } = params;
  if (!Array.isArray(retrievalInclude) || Array.from(retrievalInclude).some(k => !retrievalFields.has(k))) {
    throw new ResponseStreamProtocolError('Invalid stored response selectors', responseId);
  }
  const selectors = [...new Set(retrievalInclude)];
  checks.retrievalInclude = selectors;
  if (cursor == null) checkLookupTarget(checks);
  const query = selectors.length ? { include: [...selectors] } : {};
  const route = responseAPI(client, `/responses/${responseId}`, responseId, params.beta);
  return { checks, api: route.api, query: { ...query, ...route.query }, options };
}

/** One JSON GET. A pending response, retryable error or lost connection never initiates a write. */
export async function retrieveStoredResponse(client, request, params = {}) {
  const { checks, api, query, options } = retrieval(client, request, params);
  const { responseId } = checks;
  const reply = await checkedRecoveryReply(api.retrieve(responseId, query, options), responseId);
  return readResponseResource(recoveredResource(reply, checks), checks);
}

/** One streaming GET from the last verified event. No re-creation or automatic retries. */
export async function resumeStoredResponse(client, request, params = {}) {
  const { cursor } = params;
  if (!(cursor instanceof ResponseStreamCursor) || Object.hasOwn(params, 'responseId')) {
    throw new ResponseStreamProtocolError('Expected a stored Response cursor');
  }
  const responseId = cursor.response_id;
  const { checks, api, query, options } = retrieval(client, request, { ...params, responseId }, cursor);
  // JSON creation needs a fresh cursor or a checked prefix, not a bare offset.
  if (cursor.terminal || (checks.request.stream !== true && (checks.request.background === true ||
      !creationSource(checks.request) || !cursor._canCheckpoint))) {
    throw new ResponseStreamProtocolError('Expected an unfinished streaming Response', responseId);
  }
  // Reject a changed request before GET as well as on stream entry.
  checkQueue(cursor._progress, checks.request.background === true, responseId);
  const context = requestContext(checks.request, responseId, cursor, checks.toolHistory, checks.mcpApprovalRequests,
    false, checks.legacyQueue, checks.promptVersion);
  checkLookupTarget(checks, cursor, context);
  query.stream = true;
  // A stream GET needs its own padding selector, including explicit false.
  const padding = checks.request.stream_options?.include_obfuscation;
  if (padding !== undefined) query.include_obfuscation = padding;
  if (cursor.sequence_number !== null) query.starting_after = cursor.sequence_number;
  return checkedRecoveryReply(api.retrieve(responseId, query, options), responseId,
    events => readTerminal(recoveryEvents(events, checks.request, responseId, checks.legacyQueue), { ...checks, cursor }, true),
    {signal:options.signal, after:query.starting_after});
}

function bindOutputLimit(identity, resource, id, partial, requested) {
  // The server freezes its chosen limit even when the caller submitted null.
  if (resource == null || !Object.hasOwn(resource, 'max_output_tokens') || resource.max_output_tokens === undefined) {
    if (partial || (identity.max_output_tokens == null && requested == null)) return;
    throw new ResponseStreamProtocolError('Missing accepted output limit', id);
  }
  const value = resource.max_output_tokens;
  if (!Number.isInteger(value) || value < 1 || value >= 2 ** 31 ||
      (requested != null && value !== requested) ||
      (identity.max_output_tokens != null && identity.max_output_tokens !== value)) {
    throw new ResponseStreamProtocolError('Invalid or changed accepted output limit', id);
  }
  identity.max_output_tokens = value;
}

function bindResponseIdentity(identity, resource, id, partial = false, observed = false) {
  bindOutputLimit(identity, resource, id, partial);
  const ids = turnIds(resource,id);
  const current = resource?.reasoning?.context === 'current_turn';
  if (ids !== null || ((!partial || resource?.created_at !== undefined) && (identity.turns || current))) {
    const digest = toolDigest(ids,id);
    if (identity.turns && identity.turns !== digest)
      throw new ResponseStreamProtocolError('Replay changed response input transformations',id);
    identity.turns = digest;
  }
  // Only a prior terminal supplied for replay establishes a complete projection.
  const image = resolvedImage(resource, id);
  if (image != null || (!partial && identity.image != null)) {
    if (identity.image != null && identity.image !== image)
      throw new ResponseStreamProtocolError('Replay changed response image policy', id);
    identity.image = image;
  }
  for (const key of responseIdentityKeys) {
    if ((partial || (!observed && !Object.hasOwn(identity, key))) &&
        (resource == null || !Object.hasOwn(resource, key) || resource[key] === undefined)) continue;
    let value = resource?.[key] ?? null;
    if (key === 'conversation' && value !== null) {
      value = value.id;
      if (value == null) throw new ResponseStreamProtocolError('Invalid response conversation', id);
    }
    if (key === 'created_at') {
      if (value !== null) {
        if (!Number.isFinite(value) || (Number.isInteger(value) && !Number.isSafeInteger(value))) {
          throw new ResponseStreamProtocolError('Invalid response timestamp', id);
        }
        const bytes = Buffer.alloc(8);
        bytes.writeDoubleBE(value || 0);
        value = bytes.toString('hex');
      }
    } else {
      if (value !== null && (typeof value !== 'string' || !value)) {
        throw new ResponseStreamProtocolError('Invalid response identity', id);
      }
    }
    const digest = toolDigest(value, id);
    if (Object.hasOwn(identity, key) && identity[key] !== digest) {
      throw new ResponseStreamProtocolError('Replay changed response identity', id);
    }
    identity[key] = digest;
  }
}

function replaySignature(resource, id) {
  if (resource?.object !== 'response' || resource.id !== id || typeof resource.status !== 'string' ||
      !terminals.has('response.' + resource.status) || !Array.isArray(resource.output)) {
    throw new ResponseStreamProtocolError('Expected the observed terminal for this response', id);
  }
  checkToolUsage(resource, id);
  // Keep server-resolved settings and all token ledgers, including their
  // extensions. Legacy SDKs receive a different spelling of the same policy.
  const projection = ['status', 'error', 'incomplete_details', 'prompt', 'tools', 'tool_choice',
    'parallel_tool_calls', 'max_tool_calls', 'text', 'output', 'instructions',
    'reasoning', 'truncation', 'service_tier', 'personality', 'image',
    'access_programs', 'q4t_access_program', 'user', 'safety_identifier',
    'prompt_cache_key', 'prompt_cache_options', 'q4t_audio', 'completed_at',
    'usage', 'tool_usage', 'moderation', 'q4t_moderation_usage', 'temperature', 'top_p',
    'max_output_tokens', 'top_logprobs'].map(key => resource[key]);
  const retention = resource.prompt_cache_retention;
  projection.push(retention === 'in-memory' ? 'in_memory' : retention);
  return toolDigest(projection, id);
}

function replayCheck(cursor, observed, identity) {
  const { response_id: id, sequence_number: at, _progress: phase, saw_output: output, terminal } = cursor;
  const signature = terminal || observed != null ? replaySignature(observed, id) : null;
  if (signature !== null) bindResponseIdentity(identity, observed, id, false, true);
  return (sequence, kind, progress, sawOutput, response) => {
    if (sequence === 0 && kind !== 'response.created') {
      throw new ResponseStreamProtocolError('Replay requires response.created at sequence zero', id);
    }
    if (sequence === at) {
      // A numeric resume cannot prove absence of output before the cut.
      const exact = phase !== 'resumed' && phase !== 'terminal';
      const marker = phase === 'starting' ? 'response.created' : 'response.' + phase;
      if ((output && !sawOutput) || (exact && (progress !== phase ||
          output !== sawOutput || (!output && kind !== marker)))) {
        throw new ResponseStreamProtocolError('Replay conflicts with saved progress', id);
      }
    }
    if (response) {
      if (at !== null && (terminal ? sequence !== at : sequence <= at)) {
        throw new ResponseStreamProtocolError('Replay conflicts with saved position', id);
      }
      if (signature !== null && replaySignature(response, id) !== signature) {
        throw new ResponseStreamProtocolError('Replay differs from observed terminal', id);
      }
    }
  };
}

/** One full, read-only GET. The original cursor and observed result remain local. */
export async function replayStoredResponse(client, request, params = {}) {
  const { cursor, observed, ...options } = params;
  if (!(cursor instanceof ResponseStreamCursor)) {
    throw new ResponseStreamProtocolError('Expected a stored Response cursor');
  }
  checkQueue(cursor._progress, request?.background === true, cursor.response_id);
  const fresh = cursor._forReplay(observed);
  // A terminal restored separately from the cursor must match the same
  // operation and defaults as the full GET, before starting that read.
  if (observed != null) {
    const id = cursor.response_id;
    checkOperation(observed, operationSettings(request ?? {}, id, true), id, true);
    checkAgentEcho(observed,id,request?.multi_agent,true);
  }
  return resumeStoredResponse(client, request, { ...options, cursor: fresh });
}

/** One bodyless cancellation. An already finished job keeps its actual status. */
export async function cancelBackgroundResponse(client, request, params = {}) {
  const { checks, options } = knownResponse(client, request, params);
  const { request: original, responseId, toolHistory, mcpApprovalRequests } = checks;
  if (original.background !== true) {
    throw new ResponseStreamProtocolError('Expected a background request', responseId);
  }
  if (original.previous_response_id === responseId) {
    throw new ResponseStreamProtocolError('Cancellation targets the previous response', responseId);
  }
  requestContext(original, responseId, undefined, toolHistory, mcpApprovalRequests,
    false, checks.legacyQueue, checks.promptVersion);
  checks.retrievalInclude = cancellationInclude;
  localResponseCalls(checks);
  const { api, named, query } = responseAPI(client, `/responses/${responseId}/cancel`, responseId, params.beta, true);
  if (query) options.query = query;
  // The named beta resource takes header parameters before the SDK options.
  const pending = named ? api.cancel(responseId, {}, options) : api.cancel(responseId, options);
  const reply = await checkedRecoveryReply(pending, responseId);
  return readResponseResource(recoveredResource(reply, checks), checks);
}

const assistantRunEnd = new Set(['requires_action', 'cancelled', 'failed', 'completed',
  'incomplete', 'expired'].map(status => 'thread.run.' + status));
const messageEvents = new Set(['created', 'in_progress', 'delta', 'completed', 'incomplete']
  .map(status => 'thread.message.' + status));
const runSnapshots = new Set([...assistantRunEnd, 'thread.run.created', 'thread.run.queued',
  'thread.run.in_progress', 'thread.run.cancelling']);

export class AssistantStreamError extends Error {
  constructor(event) {
    super(event.data?.message || 'Assistants stream error', {cause: event.data});
    this.name = 'AssistantStreamError';
    this.event = event;
    this.data = event.data;
  }
}

function assistantId(value, expected) {
  if (typeof value !== 'string' || !value || (expected != null && expected !== value)) {
    throw new Error('Missing or conflicting Assistant stream identity');
  }
  return value;
}

function assistantOutputs(outputs) {
  if (outputs == null) return null;
  if (!Array.isArray(outputs) || !outputs.length) throw new Error('Expected nonempty Assistant tool outputs');
  const expected = new Map();
  for (const item of outputs) {
    const key = assistantId(item?.tool_call_id);
    if (expected.has(key) || typeof item.output !== 'string') {
      throw new Error('Invalid or duplicate Assistant tool output');
    }
    expected.set(key, item.output);
  }
  return expected;
}

class AssistantSteps {
  constructor(outputs) {
    this.outputs = assistantOutputs(outputs);
    this.settled = new Set();
    this.messages = new Map();
    this.steps = new Map();
    this.ended = new Set();
    this.calls = new Map();
  }

  accept(event, data) {
    const step = assistantId(data?.id);
    if (this.ended.has(step)) throw new Error('Event after the final Assistant step');
    const delta = event === 'thread.run.step.delta';
    const detail = (delta ? data.delta : data)?.step_details;
    if (delta && !this.steps.has(step)) throw new Error('Missing Assistant step before delta');
    if (delta && detail == null) return;
    const category = detail?.type;
    if (!['message_creation', 'tool_calls'].includes(category)
        || (this.steps.has(step) && this.steps.get(step) !== category)
        || (!delta && data.type !== category)) {
      throw new Error('Conflicting Assistant step type');
    }
    this.steps.set(step, category);
    if (!['thread.run.step.created', 'thread.run.step.in_progress', 'thread.run.step.delta'].includes(event)) {
      if (event !== 'thread.run.step.' + data.status) throw new Error('Conflicting Assistant step status');
      this.ended.add(step);
    }
    if (category === 'message_creation') {
      this.messages.set(step, assistantId(detail.message_creation?.message_id, this.messages.get(step)));
      return;
    }
    if (!Array.isArray(detail.tool_calls)) throw new Error('Missing Assistant tool calls');
    for (const call of detail.tool_calls) {
      if (call?.type !== 'function') continue;
      if (delta) this.fragment(step, call);
      else if (event === 'thread.run.step.completed') {
        const key = assistantId(call.id);
        const output = call.function?.output;
        if (this.settled.has(key) || typeof output !== 'string'
            || (this.outputs && this.outputs.get(key) !== output)) {
          throw new Error('Conflicting Assistant tool result');
        }
        this.settled.add(key);
      }
    }
  }

  fragment(step, call) {
    if (!validSequence(call.index)) throw new Error('Invalid Assistant function index');
    const slot = JSON.stringify([step, call.index]);
    const {id: key, function: fn} = call;
    if (!this.calls.has(slot)) {
      this.calls.set(slot, {step, key: assistantId(key), name: assistantId(fn?.name), parts: []});
    }
    const row = this.calls.get(slot);
    if ((key != null && row.key !== key) || (fn?.name != null && row.name !== fn.name)
        || typeof fn?.arguments !== 'string') {
      throw new Error('Conflicting Assistant function delta');
    }
    row.parts.push(fn.arguments);
  }

  terminal(data) {
    if (this.outputs && this.outputs.size !== this.settled.size) throw new Error('Missing Assistant tool result');
    if (data.status !== 'requires_action') {
      if (data.status === 'completed' && (this.calls.size || this.steps.size !== this.ended.size)) {
        throw new Error('Unfinished Assistant step in completed run');
      }
      return;
    }
    const action = data.required_action;
    const calls = action?.submit_tool_outputs?.tool_calls;
    const waiting = new Set([...this.calls.values()].map(row => row.step));
    if (action?.type !== 'submit_tool_outputs' || !Array.isArray(calls)
        || !calls.length || calls.length !== this.calls.size
        || waiting.size !== this.steps.size - this.ended.size
        || [...waiting].some(step => this.ended.has(step))) {
      throw new Error('Incomplete Assistant tool action');
    }
    const seen = new Set();
    let i = 0;
    for (const {key, name, parts} of this.calls.values()) {
      const call = calls[i++];
      if (seen.has(key) || this.settled.has(key) || call?.type !== 'function' || call.id !== key
          || call.function?.name !== name || call.function.arguments !== parts.join('')) {
        throw new Error('Assistant action differs from streamed function');
      }
      jsonObject(call.function.arguments, data.id, 'Assistant arguments');
      seen.add(key);
    }
  }
}

function assistantAnnotation(ref) {
  const {type, start_index: start, end_index: end, text} = ref ?? {};
  if (!['file_citation', 'file_path'].includes(type) || !validSequence(start)
      || !validSequence(end) || typeof text !== 'string' || end - start !== [...text].length) {
    throw new Error('Invalid Assistant file annotation');
  }
  const id = ref[type]?.file_id;
  if (!searchFileId(id) || (type === 'file_path' && !text)) {
    throw new Error('Invalid Assistant annotation file reference');
  }
  if (type === 'file_citation' && text && text !== '[file:' + id + ']') {
    throw new Error('Assistant citation differs from its file marker');
  }
  return {type, id, start, end, text};
}

function assistantPart(part, type) {
  if (type === 'text') return [part.text?.value, part.text?.annotations];
  if (type === 'refusal') return [part.refusal, []];
  if (type === 'image_file' || type === 'image_url') {
    const image = part[type];
    if (image?.detail != null && !['auto', 'low', 'high'].includes(image.detail)) {
      throw new Error('Invalid Assistant image detail');
    }
    return [type === 'image_file' ? image?.file_id : image?.url, [], image?.detail];
  }
  throw new Error('Invalid Assistant content type');
}

// Keep immutable values. SDK iterators can update their own snapshots as they advance.
class AssistantContent {
  parts = new Map();

  append(delta) {
    if ((delta.role != null && delta.role !== 'assistant')
        || (delta.content != null && !Array.isArray(delta.content))) {
      throw new Error('Invalid Assistant message delta');
    }
    for (const part of delta.content ?? []) {
      const {index, type} = part ?? {};
      if (!validSequence(index)) throw new Error('Invalid Assistant content index');
      const [value, annotations, detail] = assistantPart(part, type);
      if (!this.parts.has(index)) this.parts.set(index, {type, chunks: [], refs: new Map()});
      const slot = this.parts.get(index);
      if (slot.type !== type) throw new Error('Conflicting Assistant content types');
      if (detail != null) {
        if (slot.detail != null && slot.detail !== detail) throw new Error('Conflicting Assistant image detail');
        slot.detail = detail;
      }
      if ((annotations != null && !Array.isArray(annotations))
          || (value != null && typeof value !== 'string')) {
        throw new Error('Invalid Assistant message fragment');
      }
      if (value) slot.chunks.push(value);
      for (const ref of annotations ?? []) {
        if (!validSequence(ref?.index) || slot.refs.has(ref.index)) {
          throw new Error('Invalid Assistant annotation index');
        }
        slot.refs.set(ref.index, assistantAnnotation(ref));
      }
    }
  }

  verify(message) {
    const parts = message.content;
    if (!Array.isArray(parts) || [...this.parts.keys()].some(index => index >= parts.length)) {
      throw new Error('Missing Assistant message content');
    }
    for (const [index, part] of parts.entries()) {
      const type = part?.type;
      const slot = this.parts.get(index) ?? {type, chunks: [], refs: new Map()};
      if (slot.type !== type) throw new Error('Assistant message content type changed');
      const [value, annotations, detail] = assistantPart(part, type);
      if ((type === 'image_file' || type === 'image_url')
          && (!value || (slot.detail != null && slot.detail !== detail))) {
        throw new Error('Assistant image differs from stream');
      }
      if (typeof value !== 'string' || value !== slot.chunks.join('')) {
        throw new Error('Assistant message differs from streamed content');
      }
      if (!Array.isArray(annotations) || annotations.length !== slot.refs.size) {
        throw new Error('Missing or extra Assistant annotations');
      }
      const points = annotations.length ? [...value] : [];
      const positions = new Set();
      for (const [i, ref] of annotations.entries()) {
        const entry = assistantAnnotation(ref);
        if (!isDeepStrictEqual(slot.refs.get(i), entry) || entry.end > points.length
            || points.slice(entry.start, entry.end).join('') !== entry.text) {
          throw new Error('Assistant annotation differs from stream or text');
        }
        const citation = entry.type === 'file_citation';
        // A legacy point immediately follows the ASCII marker in Unicode text.
        if (citation && !entry.text) {
          const marker = '[file:' + entry.id + ']';
          if (entry.end < marker.length || points.slice(entry.end - marker.length, entry.end).join('') !== marker) {
            throw new Error('Invalid Assistant citation position');
          }
        }
        const position = entry.type + ':' + (citation ? entry.end : entry.start);
        if (positions.has(position)) throw new Error('Duplicate Assistant file annotation');
        positions.add(position);
      }
    }
  }
}

/** Check one SDK Run leg, optionally binding original IDs and submitted results. */
export async function readAssistantMessages(events, {threadId, runId, assistantId: bot, toolOutputs} = {}) {
  const content = new Map();
  const byId = new Map();
  let ended = false;
  if (threadId != null) assistantId(threadId);
  if (runId != null) assistantId(runId);
  if (bot != null) assistantId(bot);
  const steps = new AssistantSteps(toolOutputs);

  function owner(data, run = false) {
    threadId = assistantId(data?.thread_id, threadId);
    runId = assistantId(run ? data.id : data.run_id, runId);
    if (data.assistant_id != null || bot != null) bot = assistantId(data.assistant_id, bot);
  }

  for await (const frame of events) {
    const {event, data} = frame;
    if (event === 'error') throw new AssistantStreamError(frame);
    if (ended && event !== 'done') throw new Error('Event after the final Assistant run');
    if (event === 'thread.created') {
      threadId = assistantId(data?.id, threadId);
    } else if (runSnapshots.has(event)) {
      owner(data, true);
      if (assistantRunEnd.has(event)) {
        if (event !== 'thread.run.' + data.status) throw new Error('Invalid final Assistant run');
        steps.terminal(data);
        ended = true;
      }
    } else if (typeof event === 'string' && event.startsWith('thread.run.step.')) {
      if (event !== 'thread.run.step.delta') owner(data);
      steps.accept(event, data);
    } else if (messageEvents.has(event)) {
      const native = data?.object != null;
      if (event !== 'thread.message.delta') {
        owner(data);
        if ((native || data.role != null) && data.role !== 'assistant') {
          throw new Error('Invalid Assistant message role');
        }
      }
      const id = assistantId(data?.id);
      if (byId.get(id)) throw new Error('Event after the final Assistant message');
      if (event === 'thread.message.completed' || event === 'thread.message.incomplete') {
        if (event !== 'thread.message.' + data.status) throw new Error('Assistant message and event status differ');
        if (native && !content.has(id)) content.set(id, new AssistantContent());
        byId.set(id, data);
      } else {
        if (native && event === 'thread.message.delta' && data.delta == null) {
          throw new Error('Missing Assistant message delta');
        }
        if (event !== 'thread.message.delta' || data.delta != null) {
          if (!content.has(id)) content.set(id, new AssistantContent());
          if (event === 'thread.message.delta') content.get(id).append(data.delta);
        }
        byId.set(id, null);
      }
    }
  }
  if (!ended) throw new Error('Stream ended before the final Assistant run');
  for (const [key, message] of byId) {
    if (!message) throw new Error('Stream ended before the final Assistant message');
    owner(message);
    assistantId(message.id, key);
    content.get(key)?.verify(message);
  }
  const links = new Set(steps.messages.values());
  if (steps.messages.size && (steps.messages.size !== byId.size || links.size !== byId.size
      || [...links].some(id => !byId.has(id)))) {
    throw new Error('Assistant creation steps differ from messages');
  }
  return [...byId.values()];
}
