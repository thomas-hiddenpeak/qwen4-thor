import type OpenAI from 'openai';
import {indexBatchResults, type BatchResultRef} from '../client/batch_results.mjs';
import {validateBatchReceipt, type BatchRequest} from '../client/write_client.mjs';

declare const data: unknown;
declare const file: Awaited<ReturnType<OpenAI['files']['retrieve']>>;
declare const request: BatchRequest;
declare const chunks: AsyncIterable<Uint8Array>;
const job = validateBatchReceipt(data,request);
const options = {request, batchId:job.id, inputBytes:new Uint8Array(),files:[{file,chunks}]};
const rows: BatchResultRef[] = await indexBatchResults(job,options);
const status: number|null = rows[0].status_code;
// @ts-expect-error original ID must be pinned before any result chunks are read.
await indexBatchResults(job,{request, files:[], inputBytes:new Uint8Array()});
// @ts-expect-error do not pass decoded text as input bytes.
await indexBatchResults(job,{...options,inputBytes:'encoded'});
// @ts-expect-error a row without an HTTP response has no status code.
const always: number = rows[0].status_code;
