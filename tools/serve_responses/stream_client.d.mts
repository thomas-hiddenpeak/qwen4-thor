export interface VectorSearchRequest {
  query: string | readonly string[];
  filters?: Record<string, unknown> | null;
  rewrite_query?: boolean;
  max_num_results?: number;
  ranking_options?: {ranker?: 'auto' | 'none' | 'default-2024-11-15'; score_threshold?: number};
}

export interface VectorSearchPage {
  object: 'vector_store.search_results.page';
  search_query: string[];
  data: {
    file_id: string;
    filename: string;
    score: number;
    attributes: Record<string, string | number | boolean> | null;
    content: [{type: 'text'; text: string}];
  }[];
  has_more: false;
  next_page: null;
}

/** Freeze the request checks and verify an original vector search JSON response. */
export declare function prepareVectorSearch(request: VectorSearchRequest): (text: string) => VectorSearchPage;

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

type Caller = { type: 'direct' } | { type: 'program'; caller_id: string };
type AsyncFlag = { async?: boolean };
type Deferred = { defer_loading?: boolean };

type OutputWithProgram<I extends Tagged> =
  | (I extends { type: 'function_call' | 'custom_tool_call' } ? I & { caller?: Caller | null } & AsyncFlag
    : I extends { type: 'shell_call' | 'shell_call_output' | 'apply_patch_call' | 'apply_patch_call_output' }
      ? I & { caller?: Caller | null }
    : I extends { type: 'tool_search_output'; tools: (infer T extends Tagged)[] }
      ? Omit<I, 'tools'> & { tools: ToolWithProgram<T>[] } : I)
  | Exclude<ProgramItem, { type: I['type'] }>;

type CallerModes = { allowed_callers?: ('direct' | 'programmatic')[] | null };
type ProgramDefinition<T extends Tagged> =
  T extends { type: 'function' } ? T & CallerModes & AsyncFlag & Deferred & { output_schema?: Record<string, unknown> | null } :
  T extends { type: 'custom' } ? T & CallerModes & AsyncFlag & Deferred :
  T extends { type: 'mcp' } ? T & CallerModes & Deferred :
  T extends { type: 'shell' | 'apply_patch' | 'code_interpreter' } ? T & CallerModes : T;

type ToolWithProgram<T extends Tagged> =
  | (T extends { type: 'namespace'; tools: (infer Child extends Tagged)[] }
      ? Omit<T, 'tools'> & { tools: ProgramDefinition<Child>[] }
      : ProgramDefinition<T>)
  | Exclude<{ type: 'programmatic_tool_calling' }, { type: T['type'] }>;

type ProgramResourceFields = { output: Tagged[]; tools: Tagged[] };

/** Read native programs, namespaced tool declarations and attributed child calls. */
export type ProgramResponse<R extends ProgramResourceFields> = {
  [K in keyof R]: K extends 'output' ? OutputWithProgram<R['output'][number]>[]
    : K extends 'tools' ? ToolWithProgram<R['tools'][number]>[]
    : K extends 'tool_choice' ? R[K] | { type: 'programmatic_tool_calling' } : R[K];
};

/** Output item events and embedded Response objects carry the same program types. */
export type ProgramStreamEvent<E extends Tagged> =
  E extends { type: 'response.output_item.added' | 'response.output_item.done'; item: infer I extends Tagged }
    ? { [K in keyof E]: K extends 'item' ? OutputWithProgram<I> : E[K] }
    : E extends { response: infer R extends ProgramResourceFields }
      ? { [K in keyof E]: K extends 'response' ? ProgramResponse<R> : E[K] }
      : E;

/** Use with the SDK's ResponseItem or ConversationItem on stored history pages. */
export type ProgramHistoryItem<I extends Tagged> = OutputWithProgram<
  I extends { type: 'function_call_output' } ? I & { caller?: Caller | null; namespace?: string | null }
    : I extends { type: 'custom_tool_call_output' } ? I & { caller?: Caller | null } : I
>;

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

export interface ResponseCheckpointOptions {
  /** Independent application secret of at least 32 bytes. */
  key: Uint8Array;
  /** Stable tenant and workflow binding from trusted application state. */
  scope: string;
}

export class ResponseStreamCursor {
  constructor(responseId?: string | null, sequenceNumber?: number | null, sawOutput?: boolean);
  readonly response_id: string | null;
  readonly sequence_number: number | null;
  readonly saw_output: boolean;
  /** A terminal SSE event was verified. Do not resume this stream. */
  readonly terminal: boolean;
  /** Save privately with the original request and a monotonic execution ledger. */
  checkpoint(options: ResponseCheckpointOptions): string;
  static fromCheckpoint(token: string, options: ResponseCheckpointOptions & {
    responseId: string;
  }): ResponseStreamCursor;
  /** Save with the original request to pin the version across process restarts. */
  readonly prompt_version: string | null;
}

/** Pass the original body, including prompt, model, previous_response_id, conversation,
 * input, stream, text.format, include, top_logprobs, tools, tool_choice, max_tool_calls,
 * parallel_tool_calls, q4t_audio, moderation and cache prewarm. Reuse it on resume
 * and retrieval. Pending discovery, program and hosted tool events hold the
 * cursor until verified. A completed response must respect the shared native
 * tool budget across its visible output, including a resumed prefix.
 * For structured final text, check the JSON object and root keys against the
 * submitted format. The service validates the full schema. */
export interface ResponseReadOptions {
  /** Trusted registry version for generation settings, text, moderation, prewarm and tool history.
   * Preserve moderation, cache key and retention, compaction, access selection, probabilities,
   * declarations and searches. Keep one target and the public policy per MCP label.
   * Keep each file_search store list, filter, result limit and ranking setting.
   * Search hits cannot establish the originating store or grant access.
   * Preserve each web_search variant and its domain, location and image settings.
   * A preview declaration always uses live access at execution, even if its
   * REST declaration explicitly supplied external_web_access=false.
   * Keep the code_interpreter container, caller policy and output selection.
   * Retain null memory limits exactly. Only the executing service applies defaults.
   * Preserve shell environments, patch permissions, computer variants and the
   * program entry point in their original slots. Keep program workspaces separate.
   * Retain public function and custom names, namespace descriptions and
   * tool_choice separately from live overrides and later discoveries.
   * Keep output_schema and strict parameters verbatim, including local refs.
   * Discovery also validates advisory schemas before any replacement.
   * Credentials belong to the live request. The local record cannot grant access.
   * Keep original variable types and request order, including reasoning, compaction,
   * file and web search, code interpreter and paired historical client actions
   * (computer, patch, shell and local shell). Keep program fingerprints, child callers and results.
   * Agent history requires the named SDK view. Keep calls, child messages and results on their
   * original sides of the template boundary. References require their independent originals.
   * For a leading compaction
   * use one prefix only (a nonempty inherited snapshot or the matching sealed_prefix).
   * Each explicit request option replaces the entire default for that field.
   * Keep the original arguments and results, including omitted targets. Never posted. */
  promptVersion?: {
    id: string; object: 'prompt.version'; version: string;
    definition: { api?: 'responses'; request: object; readonly [key: string]: unknown };
    readonly [key: string]: unknown;
  };
  /** Trusted, previously retained pre-upgrade queued JSON. Never sent to the server. */
  legacyQueue?: {
    id: string; object: 'response'; status: 'queued'; background: true; store: true;
    created_at: number; model: string; max_output_tokens: number; output: readonly [];
    metadata: Record<string, string>; reasoning: { effort: 'xhigh'; readonly [key: string]: unknown };
    readonly [key: string]: unknown;
  };
  responseId?: string;
  request?: object;
  /** Trusted local snapshots for tool declarations and program identities. Never posted, never
   * treated as current MCP approval decisions. Supply each reference once. */
  toolHistory?: {
    /** Trusted JSON retained at the original dispatch. Supply inherited for
     * a stored parent or conversation, or submit complete explicit input.
     * Never submit this option to the API. The service verifies sealed grants. */
    program_dispatches?: readonly {
      request: object;
      response_id: string;
      response: object;
      /** Original registered version, separate from the continuation's prompt. */
      prompt_version?: NonNullable<ResponseReadOptions['promptVersion']>;
      /** Only proposals independently kept for this original dispatch. */
      mcp_approval_requests?: NonNullable<ResponseReadOptions['mcpApprovalRequests']>;
      tool_history?: Omit<NonNullable<ResponseReadOptions['toolHistory']>, 'program_dispatches'>;
    }[];
    /** Complete resolved items before this request, including program dispatches,
     * children and receipts in order. Use [] only for a verified empty history.
     * These IDs do not establish permissions or verify program fingerprints. */
    inherited?: ({ conversation: string; previous_response_id?: never } |
      { previous_response_id: string; conversation?: never }) & { items: readonly object[] };
    /** Pre-write originals for item references and saved function or local shell results with an ID but no
     * call_id. Include both the registered template and the submitted input.
     * Keep search originals with their full saved execution, status and IDs.
     * Register literal pairs together. A referenced call can finish in input. */
    referenced_items?: readonly { readonly id: string; readonly type?: string | null; readonly [field: string]: unknown }[];
    sealed_prefix?: { encrypted_content: string; items: readonly object[] };
  };
  /** GET selectors, [] for redacted reads, or cancellationInclude to recheck a cancellation locally. */
  retrievalInclude?: readonly string[];
  /** Local proposals for this turn's decisions. Required for live decisions in a registered
   * template. Decisions before the final sealed compaction are historical. Never posted. */
  mcpApprovalRequests?: readonly {
    type: 'mcp_approval_request';
    id: string;
    server_label: string;
    name: string;
    arguments: string;
  }[];
}

export interface ResponseReviewUsage {
  q4t_moderation_usage?: {
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    model_steps: number;
  };
}

export interface ResponseSpeech {
  q4t_audio?: {
    format: 'pcm16';
    sample_rate_hz: 24000;
    channels: 1;
    data: string;
    transcript: string;
    sha256: string;
  };
}

export function readResponseResource<R extends Resource>(
  resource: R, options?: ResponseReadOptions,
): R & ResponseReviewUsage & ResponseSpeech;

/** Require the submitted json_object or json_schema format. Return only the
 * parent's checked JSON verbatim, or null for a non-answer turn. */
export function responseStructuredText(
  resource: Resource, options: ResponseReadOptions & { request: object },
): string | null;

/** Select client functions and custom tools after checking the terminal.
 * Replayed calls still require the application's execution ledger. */
export function responseClientCalls<T extends Tagged>(
  resource: Resource & { output: readonly T[] }, options?: ResponseReadOptions,
): Array<T & { type: 'function_call' | 'custom_tool_call' }>;

export type ResponseMcpProposal = NonNullable<ResponseReadOptions['mcpApprovalRequests']>[number];
export type ResponseMcpDecision = {
  proposal: ResponseMcpProposal; approve: boolean; reason?: string | null;
};

/** Match reviewed proposals without I/O. Send only input. Retain the returned
 * mcpApprovalRequests locally to check the next receipt. */
export function responseMcpDecisions(
  resource: Resource & { output: readonly Tagged[] },
  decisions: readonly ResponseMcpDecision[],
  options: ResponseReadOptions & { request: object; responseId: string },
): {
  input: { type: 'mcp_approval_response'; approval_request_id: string; approve: boolean; reason?: string | null }[];
  mcpApprovalRequests: ResponseMcpProposal[];
};

type ToolCacheBreakpoint = { mode: 'explicit'; ttl?: '30m' | '12h' };
/** Custom results and direct conversation appends use the stricter part union. */
export type ResponseAppendResultPart = (Exclude<CompactInputPart, { type: 'input_file' }> |
  (Extract<CompactInputPart, { type: 'input_file' }> & { detail?: 'auto' | 'low' | 'high' })) & {
    prompt_cache_breakpoint?: ToolCacheBreakpoint;
  };
export type ResponseToolResultPart = (
  | { type: 'input_text'; text: string }
  | { type: 'input_image'; detail?: 'auto' | 'low' | 'high' | 'original';
      file_id?: string | null; image_url?: string | null }
  | { type: 'input_file'; detail?: 'auto' | 'low' | 'high'; file_id?: string | null;
      file_url?: string | null; file_data?: string | null; filename?: string | null }
) & { prompt_cache_breakpoint?: ToolCacheBreakpoint | null };
export type ResponseToolOutput = (
  | { type: 'function_call_output'; output: string | ResponseToolResultPart[] }
  | { type: 'custom_tool_call_output'; output: string | ResponseAppendResultPart[] }
) & {
  call_id: string;
  caller?: Extract<Caller, { type: 'program' }>;
};

export type ResponseToolOutputOptions = ResponseReadOptions & {
  request: object; responseId: string; confirmedCallIds?: readonly string[];
};

/** Only a direct append can store a subset of synchronous results with partialAppend. */
export function responseToolOutputs(
  resource: Resource & { output: readonly Tagged[] },
  results: ReadonlyMap<string, string | readonly ResponseAppendResultPart[]>,
  options: ResponseToolOutputOptions & { conversationId: string; partialAppend?: boolean },
): (ResponseToolOutput & { output: string | ResponseAppendResultPart[] })[];

/** Assemble Responses input in call order. Confirm earlier items only
 * from verified writes for this response. */
export function responseToolOutputs(
  resource: Resource & { output: readonly Tagged[] },
  results: ReadonlyMap<string, string | readonly ResponseToolResultPart[]>,
  options: ResponseToolOutputOptions & { conversationId?: never; partialAppend?: false },
): ResponseToolOutput[];

/** Caller-retained targets in submitted result order. Exclude MCP decisions.
 * Preserve stored originals separately from verified returned items. */
export type ResponseSubmissionTargets = {
  call_ids: readonly string[];
  stored_items?: readonly object[];
  resolved_items?: readonly object[];
};

/** Validate an original tool-only submission before accepting a receipt.
 * For implicit targets on a mutable conversation, first read the original
 * receipt or response input pages and supply their verified result items.
 * Pass the destination conversation ID for an append. For a Responses
 * follow-up, supply the new mcpDecisions separately from the parent's
 * mcpApprovalRequests. Use an empty result map for decisions alone. No I/O. */
export function verifiedResponseToolSubmission<T extends { items: readonly unknown[] }>(
  resource: Resource & { output: readonly Tagged[] },
  results: ReadonlyMap<string, string | readonly ResponseAppendResultPart[]>,
  submitted: T,
  options: ResponseToolOutputOptions & { conversationId: string; partialAppend?: boolean; mcpDecisions?: never;
    submissionTargets?: ResponseSubmissionTargets },
): T;
export function verifiedResponseToolSubmission<T extends { input: readonly unknown[] }>(
  resource: Resource & { output: readonly Tagged[] },
  results: ReadonlyMap<string, string | readonly ResponseToolResultPart[]>,
  submitted: T,
  options: ResponseToolOutputOptions & { conversationId?: never; partialAppend?: false; mcpDecisions?: readonly ResponseMcpDecision[];
    submissionTargets?: ResponseSubmissionTargets },
): T;

/** With request.stream set to true, keep visible messages replayable until their received text is verified. */
export function readResponseTerminal<R extends Resource>(
  events: AsyncIterable<Event<R>> | Iterable<Event<R>>,
  options?: ResponseReadOptions & {
    cursor?: ResponseStreamCursor;
    retrieveStored?: (responseId: string) => R | PromiseLike<R>;
  },
): Promise<R & ResponseReviewUsage & ResponseSpeech>;

/** A pending JSON lookup. Only SDK-verified notices can be checkpointed. */
export class ResponsePending extends Error {
  constructor(responseId: string, status: 'queued' | 'in_progress');
  readonly response_id: string;
  readonly status: 'queued' | 'in_progress';
  checkpoint(options: ResponseCheckpointOptions): string;
  static fromCheckpoint(token: string, options: ResponseCheckpointOptions & {
    responseId: string;
  }): ResponsePending;
}

/** One read-only lookup using the exact original wire body and native capabilities. */
export function recoverStoredResponse<R extends Resource = Resource>(
  client: { responses: { create(body: object, options: {
    headers: Record<string, string>; maxRetries: number; signal?: AbortSignal;
    fetchOptions: { redirect: 'error' };
  }): PromiseLike<unknown> } },
  request: object,
  options: Pick<ResponseReadOptions, 'responseId' | 'toolHistory' | 'mcpApprovalRequests' | 'legacyQueue' | 'promptVersion'> & {
    /** Previous verified JSON observation for the same ID, request and selectors. */
    pending?: ResponsePending;
    key: string; capabilities: object; multiAgent?: boolean; beta?: boolean; signal?: AbortSignal;
  },
): Promise<R & ResponseReviewUsage & ResponseSpeech & { object: 'response'; store: true }>;

type CompactState = 'completed' | 'in_progress' | 'incomplete';
type CompactInputPart =
  | { type: 'input_text'; text: string }
  | { type: 'input_image'; detail: 'auto' | 'low' | 'high' | 'original';
      image_url?: string | null; file_id?: string | null }
  | { type: 'input_file'; file_id?: string | null; file_url?: string; file_data?: string; filename?: string };
type CompactToken = { bytes: number[]; logprob: number; token: string };
type CompactOutputPart =
  | { type: 'output_text'; text: string;
      annotations: (CompactAgentAnnotation | { type: 'file_path'; file_id: string; index: number })[];
      logprobs?: (CompactToken & { top_logprobs: CompactToken[] })[] }
  | { type: 'refusal'; refusal: string };
type CompactWebImage = {
  type: 'image_result'; image_url: string; source_website_url: string;
  thumbnail_url?: string | null; caption?: string | null;
  image_width?: number | null; image_height?: number | null;
  thumbnail_width?: number | null; thumbnail_height?: number | null;
};
type CompactWebAction =
  | { type: 'search'; query?: string; queries?: string[]; sources?: {type: 'url'; url: string}[] }
  | { type: 'open_page'; url?: string | null }
  | { type: 'find_in_page'; pattern: string; url: string };
type CompactCall = { call_id: string; caller?: Caller | null };
type CompactAgent = { agent_name: string };
type CompactAgentAction = {
  action: 'spawn_agent' | 'interrupt_agent' | 'list_agents' | 'send_message' | 'followup_task' | 'wait_agent';
  agent?: CompactAgent | null;
  call_id: string;
};
type CompactAgentAnnotation =
  | { type: 'file_citation'; file_id: string; filename: string; index: number }
  | { type: 'url_citation'; start_index: number; end_index: number; title: string; url: string }
  | { type: 'container_file_citation'; container_id: string; file_id: string; filename: string;
      start_index: number; end_index: number };

/** Retained inputs and generated items in original order, with the SDK's existing program shapes. */
type RetainedItem<CustomStatus extends CompactState> = { id: string } & (
  | { type: 'message'; status: CompactState; role: 'user' | 'system' | 'developer'; phase?: null; agent?: never;
      content: CompactInputPart[] }
  | { type: 'message'; status: CompactState; role: 'assistant'; phase?: 'commentary' | 'final_answer' | null;
      agent?: never; content: CompactInputPart[] }
  | { type: 'message'; status: CompactState; role: 'assistant'; phase?: 'commentary' | 'final_answer' | null;
      agent?: CompactAgent | null; content: CompactOutputPart[] }
  | (CompactAgentAction & { type: 'multi_agent_call'; arguments: string })
  | (CompactAgentAction & { type: 'multi_agent_call_output';
      output: { type: 'output_text'; text: string; annotations?: CompactAgentAnnotation[] }[] })
  | (CompactCall & { type: 'function_call'; status: CompactState; name: string; arguments: string; namespace?: string })
  | (CompactCall & { type: 'custom_tool_call'; status?: CustomStatus; name: string; input: string; namespace?: string })
  | (CompactCall & { type: 'function_call_output'; status: CompactState; output: string | CompactInputPart[] })
  | (CompactCall & { type: 'custom_tool_call_output'; status?: CustomStatus; output: string | CompactInputPart[] })
  | (CompactCall & { type: 'shell_call' | 'shell_call_output' | 'apply_patch_call' | 'apply_patch_call_output' })
  | { type: 'local_shell_call'; call_id: string; status: 'completed' }
  | { type: 'local_shell_call_output'; call_id?: string; output: string; status?: 'completed' | null }
  | ProgramItem
  | { type: 'additional_tools'; role: 'developer'; tools: unknown[] }
  | { type: 'tool_search_call'; execution: 'client' | 'server'; call_id: string | null; status: CompactState; arguments: unknown }
  | { type: 'tool_search_output'; execution: 'client' | 'server'; call_id: string | null; status: CompactState; tools: unknown[] }
  | { type: 'web_search_call'; status: CompactState | 'searching' | 'failed';
      action?: CompactWebAction; results?: CompactWebImage[] | null }
  | { type: 'compaction'; encrypted_content: string }
  | { type: 'code_interpreter_call' | 'computer_call' | 'computer_call_output' | 'configuration_update'
      | 'file_search_call' | 'image_generation_call'
      | 'mcp_approval_request' | 'mcp_approval_response' | 'mcp_call' | 'mcp_list_tools' | 'reasoning' }
);

export type CompactWindowItem = RetainedItem<never>;

export interface CompactWindow {
  id: string;
  object: 'response.compaction';
  created_at: number;
  image?: { context_compression: 'enabled' | 'disabled' };
  output: CompactWindowItem[];
  usage: {
    input_tokens: number; output_tokens: number; total_tokens: number;
    input_tokens_details: { cached_tokens: number; cache_write_tokens?: number };
    output_tokens_details: { reasoning_tokens: number };
  };
}

/** Pass the pending SDK request directly so HTTP status, headers and body can be checked. */
export function readCompactWindow(
  request: PromiseLike<unknown> & { asResponse(): PromiseLike<unknown> },
  options?: { multiAgent?: boolean },
): Promise<CompactWindow>;

/** A saved HTTP reply may contain internal tool state. Do not submit it as input. */
export type CompactArchive = Readonly<Omit<CompactWindow, 'output'> & {
  output: readonly RetainedItem<CompactState>[];
}>;
export function inspectCompactArchive(response: Response, options?: { multiAgent?: boolean }): Promise<CompactArchive>;

interface StoredWriteClient {
  post(path: string, options: {
    headers: Record<string, string>; maxRetries: number; signal?: AbortSignal;
    fetchOptions: { redirect: 'error' }; body: object;
  }): PromiseLike<unknown>;
  withOptions?(options: { maxRetries: number }): StoredWriteClient;
}

interface StoredInvocation {
  readonly id: string;
  readonly call_id: string;
  readonly caller?: object | null;
}

interface StoredFunction extends StoredInvocation {
  readonly namespace?: string;
  readonly status: 'completed' | 'incomplete' | 'in_progress';
  readonly created_by?: string;
}

interface StoredAction extends StoredInvocation {
  readonly caller?: Caller | null;
  readonly created_by?: string;
}

interface StoredCommandResult {
  readonly stdout: string;
  readonly stderr: string;
  readonly outcome: { readonly type: 'timeout' } | { readonly type: 'exit'; readonly exit_code: number };
  readonly created_by?: string;
}

type StoredPatch =
  | { readonly type: 'delete_file'; readonly path: string }
  | { readonly type: 'create_file' | 'update_file'; readonly path: string; readonly diff: string };

type StoredJson = string | number | boolean | null | readonly StoredJson[] | { readonly [key: string]: StoredJson };
type StoredDeclarations = readonly { readonly type: string; readonly [key: string]: StoredJson }[];

interface StoredSearch {
  readonly id: string;
  readonly call_id: string | null;
  readonly execution: 'client' | 'server';
  readonly status: StoredFunction['status'];
  readonly created_by?: string;
}

/** Public tool entries retained by the caller for a conversation append lookup. */
interface StoredSafetyCheck {
  readonly id: string;
  readonly code?: string | null;
  readonly message?: string | null;
}

type StoredPoint = { readonly x: number; readonly y: number };
type StoredPointer = StoredPoint & { readonly keys?: readonly string[] | null };
type StoredComputerAction =
  | (StoredPointer & { readonly type: 'click'; readonly button: 'left' | 'right' | 'wheel' | 'back' | 'forward' })
  | (StoredPointer & { readonly type: 'double_click'; readonly keys: readonly string[] | null })
  | (StoredPointer & { readonly type: 'move' })
  | (StoredPointer & { readonly type: 'scroll'; readonly scroll_x: number; readonly scroll_y: number })
  | { readonly type: 'drag'; readonly path: readonly StoredPoint[]; readonly keys?: readonly string[] | null }
  | { readonly type: 'keypress'; readonly keys: readonly string[] }
  | { readonly type: 'type'; readonly text: string }
  | { readonly type: 'screenshot' | 'wait' };

export type StoredToolItem =
  | { readonly type: 'computer_call'; readonly id: string; readonly call_id: string;
      readonly status: StoredFunction['status']; readonly pending_safety_checks: readonly StoredSafetyCheck[];
      readonly action?: StoredComputerAction; readonly actions?: readonly StoredComputerAction[] }
  | { readonly type: 'computer_call_output'; readonly id: string; readonly call_id: string;
      readonly status: StoredFunction['status'] | 'failed'; readonly created_by?: string;
      readonly acknowledged_safety_checks?: readonly StoredSafetyCheck[];
      readonly output: { readonly type: 'computer_screenshot' } & (
        { readonly file_id: string; readonly image_url?: never } |
        { readonly file_id?: never; readonly image_url?: string }) }
  | (StoredSearch & { readonly type: 'tool_search_call'; readonly arguments: StoredJson })
  | (StoredSearch & { readonly type: 'tool_search_output'; readonly tools: StoredDeclarations })
  | { readonly type: 'additional_tools'; readonly id: string; readonly tools: StoredDeclarations;
      readonly role: 'user' | 'assistant' | 'system' | 'developer' | 'unknown' | 'critic' | 'discriminator' | 'tool' }
  | (StoredAction & { readonly type: 'shell_call'; readonly status: StoredFunction['status'];
      readonly environment: { readonly type: 'local' } |
        { readonly type: 'container_reference'; readonly container_id: string } | null;
      readonly action: { readonly commands: readonly string[]; readonly timeout_ms: number | null;
        readonly max_output_length: number | null } })
  | (StoredAction & { readonly type: 'shell_call_output'; readonly status: StoredFunction['status'];
      readonly output: readonly StoredCommandResult[]; readonly max_output_length: number | null })
  | (StoredAction & { readonly type: 'apply_patch_call'; readonly status: 'completed' | 'in_progress';
      readonly operation: StoredPatch })
  | (StoredAction & { readonly type: 'apply_patch_call_output'; readonly status: 'completed' | 'failed';
      readonly output?: string | null })
  | { readonly type: 'local_shell_call'; readonly id: string; readonly call_id: string;
      readonly status: StoredFunction['status']; readonly action: {
        readonly type: 'exec'; readonly command: readonly string[]; readonly env: Readonly<Record<string, string>>;
        readonly timeout_ms?: number | null; readonly working_directory?: string | null; readonly user?: string | null } }
  | { readonly type: 'local_shell_call_output'; readonly id: string; readonly call_id: string;
      readonly status?: StoredFunction['status'] | null; readonly output: string }
  | (StoredFunction & { readonly type: 'function_call'; readonly name: string;
      readonly arguments: string; readonly async?: boolean })
  | (StoredFunction & { readonly type: 'function_call_output'; readonly name?: string;
      readonly output: string | readonly object[] })
  | (StoredInvocation & { readonly type: 'custom_tool_call'; readonly name: string;
      readonly input: string; readonly namespace?: string; readonly async?: boolean })
  | (StoredInvocation & { readonly type: 'custom_tool_call_output'; readonly output: string | readonly object[] })
  | { readonly type: 'mcp_approval_request'; readonly id: string; readonly name: string;
      readonly server_label: string; readonly arguments: string }
  | { readonly type: 'mcp_approval_response'; readonly id: string; readonly approve: boolean;
      readonly approval_request_id: string; readonly request_id: string; readonly reason?: string | null };

/** A public message from a trusted earlier read under the original owner. */
export interface StoredMessageItem {
  readonly id: string;
  readonly type: 'message';
  readonly role: 'user' | 'system' | 'developer' | 'assistant';
  readonly status: 'in_progress' | 'completed' | 'incomplete';
  readonly phase?: 'commentary' | 'final_answer' | null;
  readonly content: readonly (
    | { readonly type: 'input_text'; readonly text: string; readonly prompt_cache_breakpoint?: StoredJson }
    | { readonly type: 'input_image'; readonly detail: string; readonly file_id?: string | null;
        readonly image_url?: string | null; readonly prompt_cache_breakpoint?: StoredJson }
    | { readonly type: 'input_file'; readonly file_id?: string | null; readonly filename?: string;
        readonly file_data?: string; readonly file_url?: string; readonly detail?: string;
        readonly prompt_cache_breakpoint?: StoredJson }
    | { readonly type: 'output_text'; readonly text: string; readonly annotations: readonly StoredJson[];
        readonly logprobs: readonly StoredJson[] }
    | { readonly type: 'refusal'; readonly refusal: string }
  )[];
}

/** Supply the original /v1 target (including its query), JSON and idempotency key.
 * Retain the original q4t_history_id query on a guarded Chat metadata write.
 * For appends, storedToolItems and storedMessageItems are checked locally.
 * Messages must correspond to item references in this append.
 * The returned receipt describes the original write, even after later updates. */
export function recoverStoredWrite(
  client: StoredWriteClient,
  target: string,
  request: { metadata?: Record<string, string> | null; items?: readonly object[] | null },
  options: { key: string; capabilities: object; signal?: AbortSignal;
    storedToolItems?: readonly StoredToolItem[] | null;
    storedMessageItems?: readonly StoredMessageItem[] | null },
): Promise<
  | { object: 'conversation'; id: string; metadata: Record<string, string> }
  | { object: 'chat.completion'; id: string; metadata: Record<string, string> | null }
  | { object: 'list'; data: (Tagged & { id: string })[]; first_id: string; last_id: string; has_more: false }
>;

/** Read one stored JSON projection. No automatic polling, streaming or submission. */
export function retrieveStoredResponse<R extends Resource = Resource>(
  client: { responses: { retrieve(id: string, query: object, options: {
    headers?: Record<string, string>; maxRetries: number; signal?: AbortSignal;
    fetchOptions: { redirect: 'error' };
  }): PromiseLike<unknown> } },
  request: object,
  options: Pick<ResponseReadOptions, 'retrievalInclude' | 'toolHistory' | 'mcpApprovalRequests' | 'legacyQueue' | 'promptVersion'> & {
    /** Previous verified JSON observation for the same ID, request and selectors. */
    pending?: ResponsePending;
    responseId: string; multiAgent?: boolean; beta?: boolean; signal?: AbortSignal;
  },
): Promise<R & ResponseReviewUsage & ResponseSpeech & { object: 'response'; store: true }>;

/** Read one streaming GET, with the target and starting position taken from the cursor. */
export function resumeStoredResponse<R extends Resource = Resource>(
  client: { responses: { retrieve(id: string, query: object, options: {
    headers?: Record<string, string>; maxRetries: number; signal?: AbortSignal;
    fetchOptions: { redirect: 'error' };
  }): PromiseLike<unknown> } },
  request: object,
  options: Pick<ResponseReadOptions, 'retrievalInclude' | 'toolHistory' | 'mcpApprovalRequests' | 'legacyQueue' | 'promptVersion'> & {
    /** Previous verified JSON observation for the same ID, request and selectors. */
    pending?: ResponsePending;
    cursor: ResponseStreamCursor; multiAgent?: boolean; beta?: boolean; signal?: AbortSignal;
  },
): Promise<R & ResponseReviewUsage & ResponseSpeech & { object: 'response'; store: true }>;

/** One full streaming GET, preserving the cursor. Supply observed for a terminal cursor. */
export function replayStoredResponse<R extends Resource = Resource>(
  client: Parameters<typeof resumeStoredResponse>[0],
  request: object,
  options: Parameters<typeof resumeStoredResponse>[2] & { observed?: Resource },
): ReturnType<typeof resumeStoredResponse<R>>;

/** Use as retrievalInclude when re-reading a cancellation reply locally. Never sent by cancel. */
export const cancellationInclude: readonly string[];

/** Cancel one known background ID. An HTTP error does not trigger another request. */
export function cancelBackgroundResponse<R extends Resource = Resource,
  B extends { background: true } = { background: true; [key: string]: unknown }>(
  client: { responses: { cancel(id: string, options: {
    headers?: Record<string, string>; maxRetries: number; signal?: AbortSignal;
    fetchOptions: { redirect: 'error' };
  }): PromiseLike<unknown> } },
  request: B,
  options: Pick<ResponseReadOptions, 'toolHistory' | 'mcpApprovalRequests' | 'legacyQueue' | 'promptVersion'> & {
    /** Previous verified JSON observation for the same ID, request and selectors. */
    pending?: ResponsePending;
    responseId: string; multiAgent?: boolean; beta?: boolean; signal?: AbortSignal;
  },
): Promise<R & ResponseReviewUsage & ResponseSpeech & {
  object: 'response'; store: true; background: true;
  status: 'completed' | 'cancelled' | 'incomplete' | 'failed';
}>;

interface AssistantErrorEvent {
  event: 'error';
  data: { message?: string; code?: string | null; param?: string | null };
}

export class AssistantStreamError extends Error {
  constructor(event: AssistantErrorEvent);
  readonly event: AssistantErrorEvent;
  readonly data: AssistantErrorEvent['data'];
}

export interface AssistantReadOptions {
  threadId?: string;
  runId?: string;
  assistantId?: string;
  toolOutputs?: readonly {tool_call_id: string; output: string}[];
}

/** Preserve the installed Assistants SDK's message type and partial content. */
export function readAssistantMessages<E extends { event: string; data: unknown }>(
  events: AsyncIterable<E> | Iterable<E>,
  options?: AssistantReadOptions,
): Promise<Extract<E, { event: 'thread.message.completed' | 'thread.message.incomplete' }>['data'][]>;
