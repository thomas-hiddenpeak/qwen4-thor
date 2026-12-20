import OpenAI from 'openai';
import {readChatKitSessionStatus} from '../client/write_client.mjs';

declare const base: OpenAI;
const current = await readChatKitSessionStatus(base, 'cksess_1', {
  capabilities: {}, expiresAt: 17, signal: new AbortController().signal,
});
const status: 'active' | 'expired' | 'cancelled' = current.status;
const expiry: number = current.expires_at;
// @ts-expect-error A status projection never carries a secret.
current.client_secret;
// @ts-expect-error Bind the read to the original grant lifetime.
await readChatKitSessionStatus(base, 'cksess_1', {capabilities:{}});
// @ts-expect-error Require the advertised service capability.
await readChatKitSessionStatus(base, 'cksess_1', {expiresAt:17});
