import {cancelJobOnce} from './write_client.mjs';
declare const client: {withOptions(options: {maxRetries: number}): unknown};
const path = '/v1/threads/thread_a/runs/run_b/cancel';
const report = await cancelJobOnce(client, path, {signal: new AbortController().signal});
const state: 'cancelled' | 'pending' | 'other_terminal' = report.state;
const status: string = report.status;
// @ts-expect-error A job ID object cannot replace the original cancellation path.
await cancelJobOnce(client, {id: 'run_b'});
// @ts-expect-error The sender provides no retry or repeat-cancel option.
await cancelJobOnce(client, path, {maxRetries: 1});
// @ts-expect-error A cancellation status cannot prove which cancellation request succeeded.
const acknowledged: boolean = report.acknowledged;
