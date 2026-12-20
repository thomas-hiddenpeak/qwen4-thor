import {deleteResponseOnce} from './write_client.mjs';
declare const client: {withOptions(options: {maxRetries: number}): unknown};
const target = '/v1/responses/resp_x?beta=true';
const reply = await deleteResponseOnce(client, target, {multiAgent: true, signal: new AbortController().signal});
const kind: 'response.deleted' = reply.object;
const deleted: true = reply.deleted;
// @ts-expect-error The beta selector belongs to the original path.
await deleteResponseOnce(client, target, {beta: true});
// @ts-expect-error A client cannot request a retry.
await deleteResponseOnce(client, target, {maxRetries: 1});
// @ts-expect-error A stored response object cannot substitute for a path.
await deleteResponseOnce(client, {id: 'resp_x'});
