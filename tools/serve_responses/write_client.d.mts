/** Disposable SDK copy for one direct API write. A lost reply requires reconciliation. */
export declare function singleWriteClient<T extends {withOptions(...args: never[]): unknown}>(
  client: T,
): Omit<T, 'withOptions'>;

/** Send the original JSON body once and return the exact initial input count. */
export declare function countResponseInputTokens<T extends object>(
  client: {withOptions(...args: never[]): unknown},
  request: T extends readonly unknown[] ? never : T,
  options?: {beta?: boolean; multiAgent?: boolean; signal?: AbortSignal},
): Promise<number>;

type ResultOptions = {expectedModel?: string; signal?: AbortSignal};

/** q4t validates each vector and decodes the default encoding to numbers. */
export declare function createEmbeddings(
  client: {withOptions(...args: never[]): unknown},
  request: {
    input: string | string[] | number[] | number[][];
    model: string; encoding_format?: 'float' | 'base64'; dimensions?: number; user?: string;
  },
  options?: ResultOptions,
): Promise<{
  object: 'list'; model: string;
  data: {object: 'embedding'; index: number; embedding: string | number[]}[];
  usage: {prompt_tokens: number; total_tokens: number};
}>;

/** Text arrays have one result per string. A content group has one result. */
export declare function createModeration(
  client: {withOptions(...args: never[]): unknown},
  request: {
    model?: string;
    input: string | string[] | (
      {type: 'text'; text: string} | {type: 'image_url'; image_url: {url: string}}
    )[];
  },
  options?: ResultOptions,
): Promise<{
  id: string; model: string;
  results: {
    flagged: boolean; categories: Record<string, boolean>;
    category_scores: Record<string, number>;
    category_applied_input_types: Record<string, ('text' | 'image')[]>;
  }[];
}>;

type DecisionValue = string | boolean;
type DecisionQuestion = {name?: string; instructions: string | unknown[]} & (
  | {type: 'predicate'}
  | {type: 'choice'; choices: {value: DecisionValue; description?: string}[]}
  | {type: 'score'; levels: {label: string; description?: string}[]}
);
export type DecisionAnswer = {name: string | null} & (
  | {type: 'refusal'}
  | {type: 'predicate'; probability: number}
  | {type: 'choice'; choice: DecisionValue; confidence: number;
     probabilities: {value: DecisionValue; probability: number}[]}
  | {type: 'score'; score: number; confidence: number;
     probabilities: {value: number; label: string; probability: number}[]}
);

/** Check the entire result, preserving refusals and typed choice values. */
export declare function createDecision<T extends {
  model: string; input: string | unknown[]; questions: DecisionQuestion[];
}>(
  client: {withOptions(...args: never[]): unknown},
  request: T,
  options?: {signal?: AbortSignal},
): Promise<{
  model: string; answers: DecisionAnswer[];
  usage: {
    input_tokens: number; output_tokens: number; total_tokens: number;
    input_tokens_details: {cached_tokens: number; cache_write_tokens: number};
    output_tokens_details: {reasoning_tokens: number};
  };
}>;

/** The Batch view from the server at lookup time, including any partial files. */
export interface RecoveredBatch {
  id: string;
  object: 'batch';
  input_file_id: string;
  endpoint: string;
  completion_window: '24h';
  created_at: number;
  expires_at: number;
  metadata: Record<string, string> | null;
  status: 'validating' | 'in_progress' | 'finalizing' | 'completed' | 'failed' | 'expired' | 'cancelling' | 'cancelled';
  model?: string;
  request_counts: {total: number; completed: number; failed: number};
  output_file_id: string | null;
  error_file_id: string | null;
  errors: {object: 'list'; data: Array<{code: string; message: string; line?: number | null; param?: string | null}>} | null;
  usage?: {
    input_tokens: number; output_tokens: number; total_tokens: number;
    input_tokens_details: {cached_tokens: number};
    output_tokens_details: {reasoning_tokens: number};
  };
  in_progress_at?: number;
  finalizing_at?: number;
  cancelling_at?: number;
  completed_at?: number;
  cancelled_at?: number;
  failed_at?: number;
  expired_at?: number;
}

export interface BatchRequest {
  input_file_id: string; endpoint: string; completion_window: '24h';
  metadata?: Record<string, string> | null;
  output_expires_after?: {anchor: 'created_at'; seconds: number};
}

export interface BatchResultFile {
  id: string;
  object: 'file';
  filename: string;
  purpose: 'batch_output';
  status: 'processed';
  bytes: number;
  created_at: number;
  expires_at: number;
}

/** One task GET plus at most two metadata GETs, never result contents. */
export declare function readBatchSnapshot(
  client: {withOptions(...args: never[]): unknown},
  request: BatchRequest,
  options: {batchId: string; signal?: AbortSignal},
): Promise<{batch: RecoveredBatch; files: BatchResultFile[]}>;

/** Check a raw Batch resource against the original creation request. */
export declare function validateBatchReceipt(value: unknown, request: BatchRequest): RecoveredBatch;

/** Pass the exact original wire body and the live service capabilities. */
export declare function recoverBatchWrite(
  client: {withOptions(...args: never[]): unknown},
  request: BatchRequest,
  options: {key: string; capabilities: unknown; signal?: AbortSignal},
): Promise<RecoveredBatch>;


type UploadSource = {
  bytes: number;
  filename: string;
  purpose: 'assistants' | 'batch' | 'fine-tune' | 'vision' | 'user_data' | 'evals';
};

export type RecoveredUpload = UploadSource & {
  id: string;
  object: 'upload';
  created_at: number;
  expires_at: number;
} & (
  | {status: 'pending' | 'expired' | 'cancelled'; file?: never}
  | {status: 'completed'; file: UploadSource & {
      id: string; object: 'file'; status: 'processed'; created_at: number; expires_at?: number;
    }}
);

type UploadRequest = UploadSource & {
  mime_type: string;
  expires_after?: {anchor: 'created_at'; seconds: number};
};

type UploadClient = {withOptions(...args: never[]): unknown};
type KeyedUploadOptions = {key: string; capabilities: unknown; signal?: AbortSignal};
export type FileWrite = Omit<UploadRequest, 'bytes'> & {data: Uint8Array};
export type ProcessedFile = Extract<RecoveredUpload, {status: 'completed'}>['file'];
export type UploadPart = {id: string; object: 'upload.part'; created_at: number; upload_id: string};

type FileContentOptions = {expectedBytes: number; sha256: string; signal?: AbortSignal};

/** Verify the downloaded content without retaining the payload. */
export declare function verifyFileContent(
  client: UploadClient, fileId: string, options: FileContentOptions,
): Promise<{file_id: string; bytes: number; sha256: string}>;

/** Return verified bytes within a caller-supplied payload cap. */
export declare function readVerifiedFile(
  client: UploadClient, fileId: string, options: FileContentOptions & {maxBytes: number},
): Promise<Uint8Array>;

/** Initial submission only. Recover a lost reply by the original key. */
export declare function createUploadOnce(
  client: UploadClient, request: UploadRequest, options: KeyedUploadOptions,
): Promise<RecoveredUpload & {status: 'pending'}>;

/** One keyed submission using the provided bytes, name and MIME type. */
export declare function createFileOnce(
  client: UploadClient, request: FileWrite, options: KeyedUploadOptions,
): Promise<ProcessedFile>;

/** Lookup only. Include the original File ID if already known. */
export declare function recoverFileWrite(
  client: UploadClient, request: FileWrite, options: KeyedUploadOptions & {fileId?: string | null},
): Promise<ProcessedFile>;

/** One keyed Part per position, even for identical bytes. */
export declare function addUploadPartOnce(
  client: UploadClient, data: Uint8Array, options: KeyedUploadOptions & {uploadId: string},
): Promise<UploadPart>;

/** Lookup only, while the original Upload is still pending. */
export declare function recoverUploadPart(
  client: UploadClient, data: Uint8Array,
  options: KeyedUploadOptions & {uploadId: string; partId?: string | null},
): Promise<UploadPart>;

type UploadAction = {uploadId: string; signal?: AbortSignal};

/** Pass the original creation body and the exact ordered completion. */
export declare function completeUploadOnce(
  client: {withOptions(...args: never[]): unknown},
  request: UploadRequest,
  options: UploadAction & {completion: {part_ids: readonly string[]; md5?: string}},
): Promise<Extract<RecoveredUpload, {status: 'completed'}>>;

/** Send the initial cancellation. Expiry is distinct from cancellation. */
export declare function cancelUploadOnce(
  client: {withOptions(...args: never[]): unknown},
  request: UploadRequest,
  options: UploadAction,
): Promise<RecoveredUpload & {status: 'cancelled' | 'expired'}>;

/** Report the terminal state of the grant without returning a secret. */
export declare function cancelChatKitSessionOnce(
  client: {withOptions(...args: never[]): unknown},
  sessionId: string,
  options: {expiresAt: number; signal?: AbortSignal},
): Promise<{
  id: string; object: 'chatkit.session'; expires_at: number;
  status: 'cancelled' | 'expired';
}>;

/** Use the original create key and body. Pass null only for a lost creation ID. */
export declare function recoverUploadWrite(
  client: {withOptions(...args: never[]): unknown},
  request: UploadRequest,
  options: {key: string; uploadId: string | null; capabilities: unknown; signal?: AbortSignal},
): Promise<RecoveredUpload>;

/** Require the original session and content. Pass null only when the File ID was never received. */
export declare function verifyCompletedUpload(
  client: UploadClient, request: UploadRequest,
  options: KeyedUploadOptions & {uploadId: string; fileId: string | null; sha256: string},
): Promise<{
  upload: Extract<RecoveredUpload, {status: 'completed'}>;
  content: {file_id: string; bytes: number; sha256: string};
}>;

/** Use the original grant ID, its expiry and the current service capabilities. */
export declare function readChatKitSessionStatus(
  client: {withOptions(...args: never[]): unknown},
  sessionId: string,
  options: {expiresAt: number; capabilities: unknown; signal?: AbortSignal},
): Promise<{
  id: string;
  object: 'q4t.chatkit.session_status';
  status: 'active' | 'cancelled' | 'expired';
  expires_at: number;
}>;

/** Initial deletion only. Keep ?beta=true on the original target when applicable. */
export declare function deleteResponseOnce(
  client: {withOptions(...args: never[]): unknown},
  target: string,
  options?: {multiAgent?: boolean; signal?: AbortSignal},
): Promise<{id: string; object: 'response.deleted'; deleted: true}>;

/** Send the initial cancellation once. No retry or automatic readback. */
export declare function cancelJobOnce(
  client: {withOptions(...args: never[]): unknown},
  target: string,
  options?: {signal?: AbortSignal},
): ReturnType<typeof readCancellationStatus>;

/** A current observation. It cannot establish which request changed the job. */
export declare function readCancellationStatus(
  client: {withOptions(...args: never[]): unknown},
  target: string,
  options?: {signal?: AbortSignal},
): Promise<{
  id: string;
  object: 'batch' | 'eval.run' | 'thread.run' | 'vector_store.files_batch' | 'vector_store.file_batch';
  status: string;
  state: 'cancelled' | 'pending' | 'other_terminal';
}>;

/** Current store timestamps only. No attribution to a particular search. */
export declare function readVectorActivity(
  client: {withOptions(...args: never[]): unknown},
  target: string,
  options?: {signal?: AbortSignal},
): Promise<{
  id: string;
  status: 'in_progress' | 'completed' | 'expired';
  last_active_at: number;
  expires_at: number | null;
}>;

/** List by ID without touching the idle timer. not_seen does not prove deletion. */
export declare function readContainerVisibility(
  client: {withOptions(...args: never[]): unknown},
  containerId: string,
  options?: {maxPages?: number; signal?: AbortSignal},
): Promise<
  | {id: string; state: 'not_seen'}
  | {id: string; state: 'running' | 'expired'; created_at: number; last_active_at: number}
>;

type HistoryPage = {
  object: 'list';
  data: Array<{id: string; type: string; [key: string]: unknown}>;
  first_id: string;
  last_id: string;
  has_more: boolean;
};

/** Fetch a known item once, with the original selection and no pagination. */
export declare function readConversationItem(
  client: {withOptions(...args: never[]): unknown},
  conversationId: string,
  itemId: string,
  options?: {include?: readonly string[]; signal?: AbortSignal},
): Promise<HistoryPage['data'][number]>;

/** Read one conversation page after the last processed ID. */
export declare function readConversationItemPage(
  client: {withOptions(...args: never[]): unknown},
  conversationId: string,
  options?: {
    processedIds?: readonly string[];
    order?: 'asc' | 'desc';
    limit?: number;
    include?: readonly string[];
    signal?: AbortSignal;
  },
): Promise<HistoryPage>;

/** Pass processedIds in reading order. A non-null after must match the last ID. */
export declare function readResponseInputPage(
  client: {withOptions(...args: never[]): unknown},
  responseId: string,
  options?: {
    after?: string | null;
    processedIds?: readonly string[];
    order?: 'asc' | 'desc';
    limit?: number;
    include?: readonly string[];
    beta?: boolean;
    multiAgent?: boolean;
    signal?: AbortSignal;
  },
): Promise<HistoryPage>;
