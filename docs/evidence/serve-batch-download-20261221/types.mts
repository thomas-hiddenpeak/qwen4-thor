import type OpenAI from 'openai';
import {readBatchResults, readBatchGeneration} from '../client/batch_results.mjs';
import type {BatchRequest} from '../client/write_client.mjs';

declare const client: OpenAI;
declare const request: BatchRequest;
declare const inputBytes: Uint8Array;
declare const inputSha256: string;
declare const batchId: string;
const options = {batchId,inputBytes,inputSha256,maxBytes: 1000000};
const {files,rows} = await readBatchResults(client, request, {...options, fileDigests:'from_origin'});
const fileDigests = Object.fromEntries(files.map(f => [f.file.id, f.sha256]));
const again = await readBatchResults(client, request, {...options, fileDigests});
const status: string = again.batch.status;
for (const row of rows) {
  if ('input_offset' in row && row.status_code === 200) {
    const bytes = files.find(f => f.file.id === row.file_id)!.chunks;
    readBatchGeneration(row, {
      inputLine:inputBytes.subarray(row.input_offset, row.input_offset+row.input_bytes),
      resultLine:bytes.subarray(row.offset,row.offset+row.bytes),
    });
  }
}
// @ts-expect-error caller must choose a source mode
await readBatchResults(client,request,options);
// @ts-expect-error maxBytes is mandatory even on first receipt
await readBatchResults(client,request,{batchId,inputBytes,inputSha256,fileDigests:'from_origin'});
// @ts-expect-error a digest cannot be absent in the pin set
await readBatchResults(client,request,{...options,fileDigests:{key:null}});
