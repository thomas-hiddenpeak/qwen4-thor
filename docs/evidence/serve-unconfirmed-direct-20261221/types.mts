import {cancelChatKitSessionOnce, cancelUploadOnce, completeUploadOnce} from './write_client.mjs';
declare const client: {withOptions(options: {maxRetries: number}): unknown};
declare const uploadId: string;
const original = {filename:'a', purpose:'user_data', mime_type:'text/plain', bytes:0} as const;
const done = await completeUploadOnce(client, original, {uploadId, completion:{part_ids:[]}});
const fileId: string = done.file.id;
const stopped = await cancelUploadOnce(client, original, {uploadId});
const state: 'cancelled' | 'expired' = stopped.status;
const session = await cancelChatKitSessionOnce(client, 'cksess_x', {expiresAt:10});
const status: 'cancelled' | 'expired' = session.status;
// @ts-expect-error The completion must include its parts.
await completeUploadOnce(client, original, {uploadId});
// @ts-expect-error A lost reply cannot be recovered by omitting the session identity.
await cancelChatKitSessionOnce(client, 'cksess_x');
// @ts-expect-error The helper never returns a secret.
console.log(session.client_secret);
