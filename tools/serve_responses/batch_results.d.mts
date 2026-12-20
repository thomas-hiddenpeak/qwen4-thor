import type { BatchRequest } from './write_client.mjs';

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

/** Validate a raw q4t Batch and both trusted downloads before returning any byte references. */
export declare function indexBatchResults(
  batch: unknown,
  options: {
    request: BatchRequest;
    batchId: string;
    inputBytes: BatchBytes;
    inputSha256?: string;
    files: readonly BatchDownload[];
  },
): Promise<BatchResultRef[]>;
