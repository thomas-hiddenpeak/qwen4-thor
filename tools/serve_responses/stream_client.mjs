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

/** Consume the SDK iterator to EOF, preserving its terminal resource and errors. */
export async function readResponseTerminal(events, { responseId } = {}) {
  let terminal;
  for await (const event of events) {
    if (event.type === 'error') throw new ResponseStreamError(event, responseId);
    if (terminal) throw new ResponseStreamProtocolError('Event after terminal response', responseId);
    if (!terminals.has(event.type) && !snapshots.has(event.type)) continue;
    const resource = event.response;
    if (typeof resource?.id !== 'string' || !resource.id) {
      throw new ResponseStreamProtocolError('Response event has no resource ID', responseId);
    }
    if (responseId != null && resource.id !== responseId) {
      throw new ResponseStreamProtocolError('Response ID changed in stream', responseId);
    }
    responseId = resource.id;
    if (terminals.has(event.type)) {
      if (resource.status !== terminals.get(event.type)) {
        throw new ResponseStreamProtocolError('Terminal event and resource status differ', responseId);
      }
      terminal = resource;
    }
  }
  if (!terminal) throw new ResponseStreamProtocolError('Stream ended before a terminal response', responseId);
  return terminal;
}
