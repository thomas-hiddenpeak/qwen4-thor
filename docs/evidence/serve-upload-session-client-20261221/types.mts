import {
  createUploadOnce, recoverUploadWrite, addUploadPartOnce, completeUploadOnce, type RecoveredUpload,
} from '../../../tools/serve_responses/write_client.mjs';
declare const client: {withOptions(options: object): unknown};
declare const capabilities: unknown;
const data = new Uint8Array([65,0,255]);
const spec = {bytes:data.length, filename:'a.txt', mime_type:'text/plain', purpose:'user_data'} as const;
const opts = {key:'session',capabilities};
const created = await createUploadOnce(client,spec,opts);
const status: 'pending' = created.status;
const uploadId = created.id;
const part = await addUploadPartOnce(client,data,{key:'part',capabilities,uploadId});
const done = await completeUploadOnce(client,spec,{uploadId,completion:{part_ids:[part.id]}});
const fileId: string = done.file.id;
const restored: RecoveredUpload = await recoverUploadWrite(client,spec,{...opts,uploadId});
// @ts-expect-error A pending upload has no file.
created.file.id;
// @ts-expect-error Session creation needs an operation key.
await createUploadOnce(client,spec,{capabilities});
// @ts-expect-error Creation needs a byte count.
await createUploadOnce(client,{...spec,bytes:null},opts);
// @ts-expect-error Unknown ID must be explicit on recovery.
await recoverUploadWrite(client,spec,opts);
