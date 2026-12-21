import {verifyFileContent, readVerifiedFile} from '../../../tools/serve_responses/write_client.mjs';

declare const client: {withOptions(options: object): unknown};
declare const fileId: string;
declare const expectedBytes: number;
declare const sha256: string;
const options = {expectedBytes, sha256, signal:new AbortController().signal};
const verified = await verifyFileContent(client,fileId,options);
const bytes: Uint8Array = await readVerifiedFile(client,fileId,{...options,maxBytes:1024});
const original: string = verified.file_id;
// @ts-expect-error Size and digest are independent checks.
await verifyFileContent(client,fileId,{sha256});
// @ts-expect-error Must have a trusted digest.
await readVerifiedFile(client,fileId,{expectedBytes,maxBytes:1024});
// @ts-expect-error Payload delivery requires an explicit limit.
await readVerifiedFile(client,fileId,options);
// @ts-expect-error Digest-only verification returns a receipt.
const chunk: Uint8Array = verified;
