import type OpenAI from 'openai';
import {readBatchSnapshot, type BatchRequest, type BatchResultFile} from '../client/write_client.mjs';
import {indexBatchResults} from '../client/batch_results.mjs';

declare const client: OpenAI;
declare const original: BatchRequest;
declare const batchId: string;
declare const inputBytes: Uint8Array;
declare const chunks: (id: string) => AsyncIterable<Uint8Array>;
const snapshot = await readBatchSnapshot(client, original, {batchId,signal:new AbortController().signal});
const files = snapshot.files.map(file => ({file,chunks:chunks(file.id)}));
const file: BatchResultFile = files[0].file;
const ttl: number = file.expires_at - file.created_at;
if (files.length) await indexBatchResults(snapshot.batch, {request:original,batchId,inputBytes,files});
// @ts-expect-error use a previously saved ID
await readBatchSnapshot(client, original, {});
// @ts-expect-error no client replay selector
await readBatchSnapshot(client, {...original,q4t_replay_only:true}, {batchId});
