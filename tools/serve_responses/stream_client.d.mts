interface Resource {
  id: string;
  status?: string | null;
}

interface Event<R extends Resource> {
  type: string;
  response?: R;
  sequence_number?: number;
}

interface ErrorEvent {
  type: 'error';
  message: string;
  code?: string | null;
  param?: string | null;
  sequence_number?: number;
}

export class ResponseStreamError extends Error {
  constructor(event: ErrorEvent, responseId?: string);
  readonly event: ErrorEvent;
  readonly response_id?: string;
  readonly code?: string | null;
  readonly param?: string | null;
  readonly sequence_number?: number;
}

export class ResponseStreamProtocolError extends Error {
  constructor(message: string, responseId?: string);
  readonly response_id?: string;
}

export class ResponseStreamCursor {
  constructor(responseId?: string | null, sequenceNumber?: number | null);
  readonly response_id: string | null;
  readonly sequence_number: number | null;
}

export function readResponseTerminal<R extends Resource>(
  events: AsyncIterable<Event<R>> | Iterable<Event<R>>,
  options?: {
    responseId?: string;
    cursor?: ResponseStreamCursor;
    retrieveStored?: (responseId: string) => R | PromiseLike<R>;
  },
): Promise<R>;
