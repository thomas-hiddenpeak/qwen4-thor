import {
  createFileOnce, recoverFileWrite, addUploadPartOnce, recoverUploadPart,
  type ProcessedFile, type FileWrite, type UploadPart,
} from '../../../tools/serve_responses/write_client.mjs';

declare const client: {withOptions(options: object): unknown};
declare const capabilities: unknown;
declare const uploadId: string;
const file = {key: 'file-key', capabilities};
const part = {key: 'part-key', capabilities, uploadId};
const data = new Uint8Array([65, 0, 255]);
const request: FileWrite = {data, filename: 'a.txt', purpose: 'user_data', mime_type: 'text/plain'};
const sent: ProcessedFile = await createFileOnce(client, request, file);
const recovered: ProcessedFile = await recoverFileWrite(client, request, {...file, fileId: sent.id});
const piece: UploadPart = await addUploadPartOnce(client, data, part);
const result: UploadPart = await recoverUploadPart(client, data, {...part, partId: piece.id});
// @ts-expect-error Requires the original bytes.
await createFileOnce(client, {...request, data: 'A'}, file);
// @ts-expect-error Requires a capability document.
await recoverFileWrite(client, request, {key: 'file-key'});
// @ts-expect-error Must identify the pending upload.
await addUploadPartOnce(client, data, file);
// @ts-expect-error Must pass an operation key.
await recoverUploadPart(client, data, {uploadId, capabilities});
