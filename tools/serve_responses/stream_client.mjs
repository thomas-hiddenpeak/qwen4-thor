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

function validSequence(value) {
  return Number.isSafeInteger(value) && value >= 0;
}

/** The last contiguous position that can be skipped when retrieving this response. */
export class ResponseStreamCursor {
  #responseId;
  #sequenceNumber;

  constructor(responseId = null, sequenceNumber = null) {
    if (responseId !== null && (typeof responseId !== 'string' || !responseId)) {
      throw new TypeError('Expected a nonempty response ID');
    }
    if (sequenceNumber !== null && (responseId === null || !validSequence(sequenceNumber))) {
      throw new TypeError('A saved sequence requires an ID and a nonnegative safe integer');
    }
    this.#responseId = responseId;
    this.#sequenceNumber = sequenceNumber;
  }

  get response_id() { return this.#responseId; }
  get sequence_number() { return this.#sequenceNumber; }

  _bind(id) {
    if (typeof id !== 'string' || !id) {
      throw new ResponseStreamProtocolError('Missing response ID for stream cursor', this.#responseId ?? undefined);
    }
    if (this.#responseId !== null && this.#responseId !== id) {
      throw new ResponseStreamProtocolError('Response ID differs from stream cursor', this.#responseId);
    }
    this.#responseId = id;
  }

  _record(id, sequence, commit) {
    const next = this.#sequenceNumber === null ? 0 : this.#sequenceNumber + 1;
    if (!validSequence(sequence) || sequence !== next) {
      throw new ResponseStreamProtocolError('Unexpected response event sequence', this.#responseId ?? id);
    }
    this._bind(id);
    if (commit) this.#sequenceNumber = sequence;
  }
}

/** Consume the SDK iterator to EOF, preserving its terminal resource and errors. */
export async function readResponseTerminal(events, { responseId, cursor, retrieveStored } = {}) {
  if (cursor && responseId != null) cursor._bind(responseId);
  responseId = cursor?.response_id ?? responseId;
  let terminal;
  let terminalSequence;
  for await (const event of events) {
    const kind = event?.type;
    if (kind === 'error') throw new ResponseStreamError(event, responseId);
    if (terminal) throw new ResponseStreamProtocolError('Event after terminal response', responseId);
    if (typeof kind !== 'string' || !kind) {
      throw new ResponseStreamProtocolError('Missing response event type', responseId);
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
      }
    }
    if (cursor) cursor._record(responseId, event.sequence_number, !terminal);
  }
  if (!terminal) {
    if (retrieveStored == null || typeof responseId !== 'string' || !responseId) {
      throw new ResponseStreamProtocolError('Stream ended before a terminal response', responseId);
    }
    const resource = await retrieveStored(responseId);
    if (resource?.object !== 'response' || resource.id !== responseId) {
      throw new ResponseStreamProtocolError('Stored response differs from the streamed resource', responseId);
    }
    if (!storedTerminals.has(resource.status)) {
      throw new ResponseStreamProtocolError('Stored response has no terminal status', responseId);
    }
    return resource;
  }
  // A terminal followed by a broken connection must still be replayable.
  if (cursor) cursor._record(responseId, terminalSequence, true);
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
