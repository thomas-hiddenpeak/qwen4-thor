import OpenAI from 'openai';
import {recoverStoredResponse, retrieveStoredResponse, cancelBackgroundResponse, ResponsePending} from './client/tools/serve_responses/stream_client.mjs';
declare const api: OpenAI;
declare const caps: object;
const body = {input: 'hi', stream: true as const};
try {
  const reply = await recoverStoredResponse(api, body, {key:'key', capabilities:caps});
  const stored: true = reply.store;
  const id: string = reply.id;
} catch (error) {
  if (!(error instanceof ResponsePending)) throw error;
  const status: 'queued'|'in_progress' = error.status;
}
// @ts-expect-error Lookup must include the original key
await recoverStoredResponse(api, body, {capabilities:caps});
// @ts-expect-error Do not accept caller-injected fallback callbacks
await recoverStoredResponse(api, body, {key:'key', capabilities:caps, retrieveStored:()=>({})});
const result = await retrieveStoredResponse(api, body, {responseId: 'resp_1',
  retrievalInclude: ['file_search_call.results'], multiAgent: true, signal: new AbortController().signal});
const id: string = result.id;
const stored: true = result.store;
// @ts-expect-error GET requires an existing ID
await retrieveStoredResponse(api, body, {});
// @ts-expect-error Never give a GET a creation key
await retrieveStoredResponse(api, body, {responseId: 'resp_1', key: 'receipt'});
const bg = { ...body, background: true as const };
const terminal = await cancelBackgroundResponse(api, bg, { responseId: 'resp_1', multiAgent: true });
const stopped: 'cancelled' | 'failed' | 'incomplete' | 'completed' = terminal.status;
const original: true = terminal.background;
await cancelBackgroundResponse(api, {input:'Q',background:true}, {responseId:'resp_2'});
// @ts-expect-error Cancellation requires an explicit target
await cancelBackgroundResponse(api, bg, {});
// @ts-expect-error A foreground request is not cancellable
await cancelBackgroundResponse(api, body, {responseId:'resp_1'});
// @ts-expect-error Read selectors belong to a later GET
await cancelBackgroundResponse(api, bg, {responseId:'resp_1', retrievalInclude:[]});
