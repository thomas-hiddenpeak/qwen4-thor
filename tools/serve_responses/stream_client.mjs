import { createHash } from 'node:crypto';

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

function reviewPolicy(request, id) {
  if (request == null) return null;
  if (!object(request)) throw new ResponseStreamProtocolError('Expected the original request options', id);
  const options = request.moderation;
  if (options == null) return null;
  if (!object(options) || (options.policy != null && !object(options.policy))) {
    throw new ResponseStreamProtocolError('Invalid moderation policy', id);
  }
  // Copy only the original decision modes before the first await.
  const policy = { prewarm: request.prompt_cache_options?.prewarm === true };
  for (const direction of ['input', 'output']) {
    const rule = options.policy?.[direction];
    const mode = rule == null ? 'score' : rule.mode;
    if (!['score', 'block'].includes(mode)) {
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

function pcm(encoded, limit, id) {
  if (typeof encoded === 'string' && encoded.length && encoded.length <= limit) {
    const data = Buffer.from(encoded, 'base64');
    if (data.toString('base64') === encoded) return data;
  }
  throw new ResponseStreamProtocolError('Invalid canonical audio data', id);
}

// Native events are ordered as samples, audio.done, transcript, transcript.done.
// A saved cursor can start partway through any of these groups.
class Speech {
  constructor(suffix = false) {
    this.suffix = suffix;
    this.phase = 0;
    this.data = [];
    this.text = [];
    this.size = 0;
  }
  accept(kind, event, id) {
    if (!kind.startsWith('response.audio.')) {
      if (!this.phase && ['response.created', 'response.in_progress',
        'response.output_text.delta', 'response.refusal.delta'].includes(kind)) this.suffix = false;
      return;
    }
    const field = kind.slice('response.audio.'.length);
    if (this.suffix && !this.phase) {
      if (field === 'done') this.phase = 1;
      if (field === 'transcript.delta') this.phase = 2;
      if (field === 'transcript.done') this.phase = 3;
    }
    if (field === 'delta' && this.phase <= 1) {
      pcm(event.delta, 64 * 1024, id);
      this.data.push(event.delta);
      this.phase = 1;
    } else if (field === 'done' && this.phase === 1) {
      this.phase = 2;
      return;
    } else if (field === 'transcript.delta' && [2, 3].includes(this.phase)) {
      if (!shortText(event.delta, audioLimit)) throw new ResponseStreamProtocolError('Invalid speech transcript', id);
      this.text.push(event.delta);
      this.phase = 3;
    } else if (field === 'transcript.done' && this.phase === 3) {
      this.phase = 4;
      return;
    } else {
      throw new ResponseStreamProtocolError('Unexpected audio event order', id);
    }
    this.size += Buffer.byteLength(event.delta);
    if (this.size > audioLimit || this.data.length + this.text.length > audioLimit / 256) {
      throw new ResponseStreamProtocolError('Audio event capacity exceeded', id);
    }
  }
  matches(audio, stored) {
    if (!this.phase) return stored || this.suffix;
    if (!stored && this.phase !== 4) return false;
    const matches = (observed, expected, done) => {
      if (this.suffix) return done ? expected.endsWith(observed) : expected.includes(observed);
      return done ? expected === observed : expected.startsWith(observed);
    };
    return matches(this.data.join(''), audio.data, this.phase >= 2) &&
      matches(this.text.join(''), audio.transcript, this.phase === 4);
  }
}

function verifyAudio(resource, id, speech, stored) {
  const audio = resource.q4t_audio;
  if (!speech && audio == null) return resource;
  const completed = resource.status === 'completed';
  const text = completed ? speechText(resource, id) : '';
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
  const data = pcm(audio.data, audioLimit, id);
  if (data.length % 2 || audio.sha256 !== createHash('sha256').update(data).digest('hex')) {
    throw new ResponseStreamProtocolError('Invalid speech samples or digest', id);
  }
  if (speech && !speech.matches(audio, stored)) {
    throw new ResponseStreamProtocolError('Stream differs from speech receipt', id);
  }
  return resource;
}

function storedTerminal(resource, id, policy, sawOutput, speech) {
  if (typeof id !== 'string' || !id || resource?.object !== 'response' || resource.id !== id) {
    throw new ResponseStreamProtocolError('Stored response differs from the streamed resource', id);
  }
  if (!storedTerminals.has(resource.status)) {
    throw new ResponseStreamProtocolError('Stored response has no terminal status', id);
  }
  review(resource, policy, id, sawOutput);
  return verifyAudio(resource, id, speech, true);
}

/** Validate a final JSON or retrieved resource, returning the original SDK object. */
export function readResponseResource(resource, { request, responseId = resource?.id } = {}) {
  return storedTerminal(resource, responseId, reviewPolicy(request, responseId), false,
    request?.q4t_audio == null ? null : new Speech());
}

function validSequence(value) {
  return Number.isSafeInteger(value) && value >= 0;
}

/** The last contiguous position that can be skipped when retrieving this response. */
export class ResponseStreamCursor {
  #responseId;
  #sequenceNumber;
  #sawOutput;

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
  }

  get response_id() { return this.#responseId; }
  get sequence_number() { return this.#sequenceNumber; }
  get saw_output() { return this.#sawOutput; }

  _advance(verified) {
    this._bind(verified.response_id);
    this.#sequenceNumber = verified.sequence_number;
    this.#sawOutput = verified.saw_output;
  }

  _bind(id) {
    if (typeof id !== 'string' || !id) {
      throw new ResponseStreamProtocolError('Missing response ID for stream cursor', this.#responseId ?? undefined);
    }
    if (this.#responseId !== null && this.#responseId !== id) {
      throw new ResponseStreamProtocolError('Response ID differs from stream cursor', this.#responseId);
    }
    this.#responseId = id;
  }

  _record(id, sequence, commit, sawOutput = false) {
    const next = this.#sequenceNumber === null ? 0 : this.#sequenceNumber + 1;
    if (!validSequence(sequence) || sequence !== next) {
      throw new ResponseStreamProtocolError('Unexpected response event sequence', this.#responseId ?? id);
    }
    this._bind(id);
    if (commit) {
      this.#sequenceNumber = sequence;
      this.#sawOutput ||= sawOutput;
    }
  }
}

/** Consume the SDK iterator to EOF, preserving its terminal resource and errors. */
export async function readResponseTerminal(events, { responseId, cursor, retrieveStored, request } = {}) {
  if (cursor && responseId != null) cursor._bind(responseId);
  responseId = cursor?.response_id ?? responseId;
  const policy = reviewPolicy(request, responseId);
  const checkpoint = cursor;
  const speech = request?.q4t_audio == null ? null : new Speech(cursor?.sequence_number != null);
  let sawOutput = cursor?.saw_output ?? false;
  let terminal;
  let terminalSequence;
  for await (const event of events) {
    const kind = event?.type;
    if (kind === 'error') throw new ResponseStreamError(event, responseId);
    if (terminal) throw new ResponseStreamProtocolError('Event after terminal response', responseId);
    if (typeof kind !== 'string' || !kind) {
      throw new ResponseStreamProtocolError('Missing response event type', responseId);
    }
    if (speech) {
      if (cursor && cursor === checkpoint && (kind.startsWith('response.audio.') ||
          ['response.output_text.done', 'response.refusal.done'].includes(kind))) {
        // Hold the last public position until the entire speech receipt is verified.
        cursor = new ResponseStreamCursor(cursor.response_id, cursor.sequence_number, cursor.saw_output);
      }
      speech.accept(kind, event, responseId);
    }
    if (kind.endsWith('.delta') || kind.startsWith('response.output_item.') || event.output_index != null) {
      sawOutput = true;
    }
    if (terminals.has(kind) || snapshots.has(kind)) {
      const resource = event.response;
      if (typeof resource?.id !== 'string' || !resource.id) {
        throw new ResponseStreamProtocolError('Response event has no resource ID', responseId);
      }
      if (responseId != null && resource.id !== responseId) {
        throw new ResponseStreamProtocolError('Response ID changed in stream', responseId);
      }
      responseId = resource.id;
      if (terminals.has(kind)) {
        if (resource.status !== terminals.get(kind)) {
          throw new ResponseStreamProtocolError('Terminal event and resource status differ', responseId);
        }
        terminal = resource;
        terminalSequence = event.sequence_number;
      } else if (resource.output?.length || resource.q4t_audio != null || resource.output_text) {
        sawOutput = true;
      }
    }
    if (cursor) cursor._record(responseId, event.sequence_number, !terminal, sawOutput);
  }
  if (!terminal) {
    if (retrieveStored == null || typeof responseId !== 'string' || !responseId) {
      throw new ResponseStreamProtocolError('Stream ended before a terminal response', responseId);
    }
    return storedTerminal(await retrieveStored(responseId), responseId, policy, sawOutput, speech);
  }
  // A broken connection or rejected receipt must leave the terminal replayable.
  review(terminal, policy, responseId, sawOutput);
  verifyAudio(terminal, responseId, speech, false);
  if (cursor) cursor._record(responseId, terminalSequence, true);
  if (cursor !== checkpoint) checkpoint._advance(cursor);
  return terminal;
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

/** Read the authoritative message events from one official SDK Run stream. */
export async function readAssistantMessages(events) {
  const byId = new Map();
  let run, ended = false;
  for await (const frame of events) {
    const {event, data} = frame;
    if (event === 'error') throw new AssistantStreamError(frame);
    if (ended && event !== 'done') throw new Error('Event after the final Assistant run');
    if (runSnapshots.has(event)) {
      if (typeof data?.id !== 'string' || !data.id || typeof data.thread_id !== 'string' || !data.thread_id) {
        throw new Error('Missing Assistant run or thread ID');
      }
      if (run && (run.id !== data.id || run.thread_id !== data.thread_id)) {
        throw new Error('Assistant run or thread changed in stream');
      }
      run = data;
      if (assistantRunEnd.has(event)) {
        if (event !== 'thread.run.' + data.status) throw new Error('Invalid final Assistant run');
        ended = true;
      }
    }
    if (messageEvents.has(event)) {
      if (typeof data?.id !== 'string' || !data.id) throw new Error('Missing Assistant message ID');
      if (byId.get(data.id)) throw new Error('Event after the final Assistant message');
      if (event === 'thread.message.completed' || event === 'thread.message.incomplete') {
        if (event !== 'thread.message.' + data.status) throw new Error('Assistant message and event status differ');
        byId.set(data.id, data);
      } else {
        byId.set(data.id, null);
      }
    }
  }
  if (!ended) throw new Error('Stream ended before the final Assistant run');
  for (const message of byId.values()) {
    if (!message) throw new Error('Stream ended before the final Assistant message');
    if (message.run_id !== run.id || message.thread_id !== run.thread_id) {
      throw new Error('Assistant message belongs to a different run or thread');
    }
  }
  return [...byId.values()];
}
