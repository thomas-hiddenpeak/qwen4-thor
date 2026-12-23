/** Read a completed tool follow-up and its immutable input, without dispatching tools. */
import type { ResponseAppendResultPart, ResponseCheckpointOptions, ResponseMcpDecision, ResponseReadOptions,
  ResponseSubmissionTargets, ResponseToolResultPart } from './stream_client.mjs';

type Client = {withOptions(...args: never[]): unknown};
type Parent = {id: string; output: readonly {type: string}[]};
type Results<T> = ReadonlyMap<string, string | readonly T[]>;
type OriginalTargets = Omit<ResponseSubmissionTargets, 'resolved_items'> & {resolved_items?: never};
type Conversation = {conversation: string; previous_response_id?: never};
type Fixed = {previous_response_id: string; conversation?: never};
type Snapshot = {items: readonly {id: string}[]};

export interface ConfirmedToolAppend {
  conversation: string;
  submitted: {items: readonly object[]};
  targets: OriginalTargets;
  results: Results<ResponseAppendResultPart>;
  receipt: {
    object: 'list'; has_more: false; first_id: string; last_id: string;
    data: readonly {id: string}[];
  };
}

export type ToolFollowupProof = Pick<ResponseReadOptions, 'toolHistory'> & {
  request: object;
  responseId: string;
  submissionTargets: OriginalTargets;
  /** Retain both registry selections separately with literal reasoning, compaction,
   * search, code interpreter and settled client action pairs in order.
   * Keep public MCP endpoints, filters and caller rules, including later discoveries.
   * Keep each file_search declaration separately from the result visibility
   * requested for that turn. Do not copy visible hits into redacted input pages.
   * Keep web_search source and result projections independent for each turn.
   * Retain the submitted variant, query and policy. Recovery never visits a URL.
   * Keep interpreter code, public container configuration and log visibility
   * for each turn. Do not supply execution credentials as public history.
   * Keep public action declarations and their caller lists for both turns.
   * Retain container IDs on executed shell calls, including automatic assignments.
   * Preserve namespace descriptions and original direct or programmatic
   * caller permissions. An override cannot repair an invalid registered choice.
   * Preserve boolean tool_search parameter schemas. Only search accepts a boolean root.
   * An omitted strict flag still requires enough schema capacity for inference.
   * Neither selection is sent on the wire. Historical actions are never reissued. */
  parentPromptVersion?: NonNullable<ResponseReadOptions['promptVersion']>;
  /** Independently retained proposals for live decisions in the parent turn only. */
  parentMcpApprovalRequests?: NonNullable<ResponseReadOptions['mcpApprovalRequests']>;
  followupPromptVersion?: NonNullable<ResponseReadOptions['promptVersion']>;
  /** Independently saved originals for references and ID-bearing function results with
   * omitted or null call_id, and saved local shell results with an omitted call_id.
   * Keep program callers and the optional participant on each agent item separately.
   * Applies to the follow-up template. Body originals go in submissionTargets. */
  followupPromptItems?: NonNullable<ResponseReadOptions['toolHistory']>['referenced_items'];
  mcpDecisions?: readonly ResponseMcpDecision[];
  beta?: boolean;
  /** Required for registered multi-agent items and references. Independent of beta. */
  multiAgent?: boolean;
  limit?: number;
  maxPages?: number;
} & (
  | {before: Snapshot & Conversation; confirmedAppends?: readonly ConfirmedToolAppend[]}
  | {before: Snapshot & Fixed; confirmedAppends?: never}
);

type Submitted = {input: readonly object[]};
type Answer = Parent & {status: 'completed'};

/** Local inputs to readResponseTerminal for the first stream. No network access. */
export function toolFollowupBindings<T extends Submitted>(
  parent: Parent, results: Results<ResponseToolResultPart>, submitted: T,
  options: ToolFollowupProof & {followupId?: never},
): Promise<Pick<ResponseReadOptions, 'toolHistory' | 'mcpApprovalRequests' | 'promptVersion'>>;

/** GET the known response and its input pages. Keep progress unchanged on errors. */
export function readToolFollowup<T extends Submitted>(
  client: Client, parent: Parent, results: Results<ResponseToolResultPart>, submitted: T,
  options: ToolFollowupProof & {followupId: string; key?: never; capabilities?: never},
): Promise<Answer>;

/** Resume one SSE GET from a saved checkpoint, then verify every input page. */
export function resumeToolFollowup<T extends Submitted>(
  client: Client, parent: Parent, results: Results<ResponseToolResultPart>, submitted: T,
  options: ToolFollowupProof & {
    followupId: string; checkpoint: string;
    checkpointKey: ResponseCheckpointOptions['key'];
    checkpointScope: ResponseCheckpointOptions['scope'];
    key?: never; capabilities?: never; cursor?: never;
  },
): Promise<Answer>;

/** Issue only a marked lookup with the original key, then GET the input pages.
 * A ResponsePending ID may be polled. It is not a confirmed answer.
 */
export function recoverToolFollowup<T extends Submitted>(
  client: Client, parent: Parent, results: Results<ResponseToolResultPart>, submitted: T,
  options: ToolFollowupProof & {key: string; capabilities: object; followupId?: never},
): Promise<Answer>;
