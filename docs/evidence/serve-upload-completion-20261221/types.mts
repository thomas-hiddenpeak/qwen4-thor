import type OpenAI from 'openai';
import {verifyCompletedUpload} from '../client/write_client.mjs';

declare const client: OpenAI;
declare const request: Parameters<typeof verifyCompletedUpload>[1];
declare const capabilities: unknown;
declare const uploadId: string;
declare const sha256: string;
const base = {key:'create', uploadId, capabilities, sha256};
const {upload, content} = await verifyCompletedUpload(client, request, {...base, fileId:null});
const status: 'completed' = upload.status;
const fileId: string = upload.file.id;
const hash: string = content.sha256;
await verifyCompletedUpload(client, request, {...base, fileId, signal:new AbortController().signal});
// @ts-expect-error File identity must be provided explicitly
await verifyCompletedUpload(client, request, base);
// @ts-expect-error Completion always requires the Upload ID
await verifyCompletedUpload(client, request, {...base, fileId, uploadId:null});
// @ts-expect-error An unknown hash cannot establish the original content
await verifyCompletedUpload(client, request, {...base, fileId, sha256:null});
