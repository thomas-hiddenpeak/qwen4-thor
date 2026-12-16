import OpenAI from 'openai';
import {recoverStoredResponse, ResponsePending} from './client/tools/serve_responses/stream_client.mjs';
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
