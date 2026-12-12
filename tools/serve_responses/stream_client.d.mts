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

type Tagged = { type: string };
type ProgramItem =
  | { type: 'program'; id: string; call_id: string; code: string; fingerprint: string }
  | { type: 'program_output'; id: string; call_id: string; result: string;
      status: 'completed' | 'incomplete' };

type OutputWithProgram<I extends Tagged> =
  I | Exclude<ProgramItem, { type: I['type'] }>;

type ToolWithProgram<T extends Tagged> =
  | (T extends { type: 'code_interpreter' }
      ? 'allowed_callers' extends keyof T ? T : T & {
          allowed_callers?: ('direct' | 'programmatic')[] | null;
        }
      : T)
  | Exclude<{ type: 'programmatic_tool_calling' }, { type: T['type'] }>;

type ProgramResourceFields = { output: Tagged[]; tools: Tagged[] };

/** Read a program and its Code Interpreter child using the installed SDK's types. */
export type ProgramResponse<R extends ProgramResourceFields> = {
  [K in keyof R]: K extends 'output' ? OutputWithProgram<R['output'][number]>[]
    : K extends 'tools' ? ToolWithProgram<R['tools'][number]>[] : R[K];
};

/** Output item events and embedded Response objects carry the same program types. */
export type ProgramStreamEvent<E extends Tagged> =
  E extends { type: 'response.output_item.added' | 'response.output_item.done'; item: infer I extends Tagged }
    ? { [K in keyof E]: K extends 'item' ? OutputWithProgram<I> : E[K] }
    : E extends { response: infer R extends ProgramResourceFields }
      ? { [K in keyof E]: K extends 'response' ? ProgramResponse<R> : E[K] }
      : E;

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

interface AssistantErrorEvent {
  event: 'error';
  data: { message?: string; code?: string | null; param?: string | null };
}

export class AssistantStreamError extends Error {
  constructor(event: AssistantErrorEvent);
  readonly event: AssistantErrorEvent;
  readonly data: AssistantErrorEvent['data'];
}

/** Preserve the installed Assistants SDK's message type and partial content. */
export function readAssistantMessages<E extends { event: string; data: unknown }>(
  events: AsyncIterable<E> | Iterable<E>,
): Promise<Extract<E, { event: 'thread.message.completed' | 'thread.message.incomplete' }>['data'][]>;
