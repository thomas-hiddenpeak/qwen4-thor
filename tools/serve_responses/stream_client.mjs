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
  const checkType = cursor != null || retrieveStored != null;
  let terminal;
  let terminalSequence;
  for await (const event of events) {
    const kind = checkType ? event?.type : event.type;
    if (kind === 'error') throw new ResponseStreamError(event, responseId);
    if (terminal) throw new ResponseStreamProtocolError('Event after terminal response', responseId);
    if (checkType && (typeof kind !== 'string' || !kind)) {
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
