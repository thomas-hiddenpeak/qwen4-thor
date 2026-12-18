import OpenAI from 'openai';
import {recoverBatchWrite, singleWriteClient, type RecoveredBatch}
  from '../client/write_client.mjs';

declare const base: OpenAI;
const request = {input_file_id:'file_1', endpoint:'/v1/embeddings', completion_window:'24h'} as const;
const options = {key:'job', capabilities:{}, signal:new AbortController().signal};
const reply: RecoveredBatch = await recoverBatchWrite(base, {
  ...request, metadata:null, output_expires_after:{anchor:'created_at', seconds:3600},
}, options);
const failure: string | undefined = reply.errors?.data[0].code;
const total: number = reply.request_counts.total;
const output: string | null = reply.output_file_id;
const original: string = (await singleWriteClient(base).batches.create(request)).id;
// @ts-expect-error The key is required even if capabilities are current.
await recoverBatchWrite(base, request, {capabilities:{}});
// @ts-expect-error An unverified service is not sufficient.
await recoverBatchWrite(base, request, {key:'job'});
// @ts-expect-error The original body must not include a lookup flag.
await recoverBatchWrite(base, {...request, q4t_replay_only:false}, options);
// @ts-expect-error No extension of the completion window.
await recoverBatchWrite(base, {...request, completion_window:'48h'}, options);
// @ts-expect-error Output may not exist yet.
const alwaysAvailable: string = reply.output_file_id;
