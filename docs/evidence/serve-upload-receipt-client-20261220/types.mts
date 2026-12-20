import OpenAI from 'openai';
import {recoverUploadWrite, type RecoveredUpload} from '../client/write_client.mjs';

declare const base: OpenAI;
const body = {filename:'a.txt', purpose:'user_data', bytes:3, mime_type:'text/plain'} as const;
const options = {key:'create', uploadId:'upload_' + 'a'.repeat(32), capabilities:{}};
const result: RecoveredUpload = await recoverUploadWrite(base, body, options);
if (result.status === 'completed') {
  const id: string = result.file.id;
  const lifetime: number | undefined = result.file.expires_at;
} else {
  // @ts-expect-error Only a completed Upload has a file.
  const id: string = result.file.id;
}
await recoverUploadWrite(base, {...body, expires_after:{anchor:'created_at',seconds:3600}},
  {...options, uploadId:null, signal:new AbortController().signal});
// @ts-expect-error Explicitly mark a lost ID.
await recoverUploadWrite(base, body, {key:'create', capabilities:{}});
// @ts-expect-error Never allow caller override of lookup policy.
await recoverUploadWrite(base, {...body, q4t_replay_only:false}, options);
// @ts-expect-error The original create key is required.
await recoverUploadWrite(base, body, {uploadId:null, capabilities:{}});
// @ts-expect-error Capabilities must be supplied.
await recoverUploadWrite(base, body, {key:'create', uploadId:null});
// @ts-expect-error Only file creation time is supported.
await recoverUploadWrite(base, {...body, expires_after:{anchor:'last_active_at',seconds:3600}}, options);
