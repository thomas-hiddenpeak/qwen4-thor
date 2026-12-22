/** Read a completed tool follow-up and its immutable input, without dispatching tools. */
import type { ResponseAppendResultPart, ResponseMcpDecision, ResponseReadOptions,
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
  mcpDecisions?: readonly ResponseMcpDecision[];
  beta?: boolean;
  limit?: number;
  maxPages?: number;
} & (
  | {before: Snapshot & Conversation; confirmedAppends?: readonly ConfirmedToolAppend[]}
  | {before: Snapshot & Fixed; confirmedAppends?: never}
);

type Submitted = {input: readonly object[]};
type Answer = Parent & {status: 'completed'};

/** GET the known response and its input pages. Keep progress unchanged on errors. */
export function readToolFollowup<T extends Submitted>(
  client: Client, parent: Parent, results: Results<ResponseToolResultPart>, submitted: T,
  options: ToolFollowupProof & {followupId: string; key?: never; capabilities?: never},
): Promise<Answer>;

/** Issue only a marked lookup with the original key, then GET the input pages.
 * A ResponsePending ID may be polled. It is not a confirmed answer.
 */
export function recoverToolFollowup<T extends Submitted>(
  client: Client, parent: Parent, results: Results<ResponseToolResultPart>, submitted: T,
  options: ToolFollowupProof & {key: string; capabilities: object; followupId?: never},
): Promise<Answer>;
