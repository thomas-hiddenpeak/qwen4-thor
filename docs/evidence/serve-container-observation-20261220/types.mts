import OpenAI from 'openai';
import {readContainerVisibility} from '../client/write_client.mjs';

declare const client: OpenAI;
declare const id: string;
const result = await readContainerVisibility(client, id, {
  maxPages: 10, signal: new AbortController().signal,
});
const key: string = result.id;
if (result.state === 'not_seen') {
  // @ts-expect-error An absent ID has no verified timestamp.
  const last: number = result.last_active_at;
} else {
  const state: 'running' | 'expired' = result.state;
  const created: number = result.created_at;
  const last: number = result.last_active_at;
}
await readContainerVisibility(client, id);
// @ts-expect-error The caller needs a known ID.
await readContainerVisibility(client, null);
// @ts-expect-error Request parameters cannot be supplied by the caller.
await readContainerVisibility(client, id, {query: {before: id}});
// @ts-expect-error No automatic retry option.
await readContainerVisibility(client, id, {maxRetries: 2});
