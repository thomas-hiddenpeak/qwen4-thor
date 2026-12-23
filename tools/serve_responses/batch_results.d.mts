import type { BatchRequest, BatchResultFile, RecoveredBatch } from './write_client.mjs';
import type { ResponseReadOptions } from './stream_client.mjs';

export type BatchBytes = Uint8Array | Iterable<Uint8Array> | AsyncIterable<Uint8Array>;

export interface BatchDownload {
  file: {
    id: string;
    object: 'file';
    filename: string;
    purpose: string;
    status: string;
    bytes: number;
    created_at: number;
    expires_at: number;
  };
  chunks: BatchBytes;
  sha256?: string;
}

export interface BatchResultRef {
  index: number;
  custom_id: string;
  id: string;
  batch_id: string;
  batch_status: 'completed' | 'cancelled' | 'expired';
  file_id: string;
  lane: 'output' | 'error';
  /** Zero-based file offset. The length and SHA-256 include the trailing LF. */
  offset: number;
  bytes: number;
  sha256: string;
  request_id: string | null;
  status_code: number | null;
  response_status: 'completed' | 'cancelled' | 'failed' | 'incomplete' | null;
  error_code: string | null;
}

export interface BoundBatchResultRef extends BatchResultRef {
  endpoint: '/v1/chat/completions' | '/v1/responses';
  model: string;
  /** Original byte range with the line ending, if present. */
  input_offset: number;
  input_bytes: number;
  input_sha256: string;
}

interface IndexOptions {
  request: BatchRequest;
  batchId: string;
  inputBytes: BatchBytes;
  inputSha256?: string;
  files: readonly BatchDownload[];
  bindInputs?: boolean;
}

/** Validate a raw q4t Batch and both trusted downloads before returning any byte references. */
export declare function indexBatchResults(
  batch: unknown, options: IndexOptions & { bindInputs: true },
): Promise<BoundBatchResultRef[]>;
export declare function indexBatchResults(batch: unknown, options: IndexOptions): Promise<BatchResultRef[]>;

export interface BatchResults {
  batch: RecoveredBatch;
  files: { file: BatchResultFile; chunks: Uint8Array; sha256: string }[];
  rows: (BatchResultRef | BoundBatchResultRef)[];
  verification: 'from_origin' | 'pinned';
}

/** Fetch once. maxBytes bounds the sum of file payloads, excluding input and parsing overhead. */
export declare function readBatchResults(
  client: {withOptions(...args: never[]): unknown}, request: BatchRequest,
  options: {
    batchId: string;
    inputBytes: Uint8Array;
    inputSha256: string;
    /** Trusted origin for a first read, or a complete saved digest set keyed by File ID. */
    fileDigests: 'from_origin' | Readonly<Record<string, string>>;
    maxBytes: number;
    signal?: AbortSignal;
  },
): Promise<BatchResults>;

interface ChatChoice {
  finish_reason: 'stop' | 'length' | 'tool_calls' | 'function_call' | 'content_filter';
  message: Record<string, unknown>;
}

export type BatchGeneration = { id: string; model: string } & (
  | ChatChoice
  | { choices: (ChatChoice & { index: number })[] }
  | { status: NonNullable<BatchResultRef['response_status']>; output: unknown[] }
);

/** Verify both original byte ranges and the endpoint contract. Does not authorize tool execution. */
export declare function readBatchGeneration(
  ref: BoundBatchResultRef,
  options: { inputLine: Uint8Array; resultLine: Uint8Array } &
    Pick<ResponseReadOptions, 'toolHistory' | 'mcpApprovalRequests'>,
): BatchGeneration;
