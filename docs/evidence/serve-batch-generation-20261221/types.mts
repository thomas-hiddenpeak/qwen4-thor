import type OpenAI from 'openai';
import {indexBatchResults, readBatchGeneration, type BatchDownload} from '../client/batch_results.mjs';
import type {BatchRequest} from '../client/write_client.mjs';

declare const batch: Awaited<ReturnType<OpenAI['batches']['retrieve']>>;
declare const request: BatchRequest;
declare const files: BatchDownload[];
declare const inputLine: Uint8Array;
declare const resultLine: Uint8Array;

const options = {batchId: batch.id, request, files, inputBytes: inputLine};
const [row] = await indexBatchResults(batch, {...options, bindInputs: true});
const position: number = row.input_offset;
const value = readBatchGeneration(row, {inputLine, resultLine});
if ('status' in value) {
  const output: unknown[] = value.output;
} else if ('choices' in value) {
  const index: number = value.choices[0].index;
} else {
  const reason: string = value.finish_reason;
}
const [plain] = await indexBatchResults(batch, options);
// @ts-expect-error An unbound result reference lacks the input digest.
readBatchGeneration(plain, {inputLine, resultLine});
// @ts-expect-error Both source ranges are required as bytes.
readBatchGeneration(row, {inputLine, resultLine:'converted text'});
// @ts-expect-error A completion is not necessarily a text answer.
value.message.content;
