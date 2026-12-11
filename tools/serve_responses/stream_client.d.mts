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

interface ShellCommandPosition {
  output_index: number;
  command_index: number;
  sequence_number: number;
}

type ShellCommandEvent = ShellCommandPosition & (
  | { type: 'response.shell_call_command.added'; command: string }
  | { type: 'response.shell_call_command.delta'; delta: string; obfuscation?: string }
  | { type: 'response.shell_call_command.done'; command: string }
);

/** Add the native shell command variants missing from an older SDK's event union. */
export type ResponseStreamEventWithShellCommands<E extends { type: string }> =
  E | Exclude<ShellCommandEvent, { type: E['type'] }>;

interface CompactionProgressEvent {
  type: 'response.compaction.compacting';
  item_id: string;
  output_index: number;
  sequence_number: number;
}

/** Preserve the SDK's event types and supply missing native stream variants. */
export type CompatibleResponseStreamEvent<E extends { type: string }> =
  ResponseStreamEventWithShellCommands<E> |
  Exclude<CompactionProgressEvent, { type: E['type'] }>;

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
