import {readVectorActivity} from './write_client.mjs';
declare const client: {withOptions(options: {maxRetries: number}): unknown};
const target = '/v1/vector_stores/vs_fixture/search';
const report = await readVectorActivity(client, target, {signal:new AbortController().signal});
const last: number = report.last_active_at;
const expiry: number | null = report.expires_at;
const status: 'in_progress' | 'completed' | 'expired' = report.status;
// @ts-expect-error No search results can be returned by this read.
const results = report.data;
// @ts-expect-error Request bodies cannot replace the saved search path.
await readVectorActivity(client, {query:'fixture'});
// @ts-expect-error No automatic retry option.
await readVectorActivity(client, target, {maxRetries: 2});
