// Node SDK on TLS, with cancellation after the first durable tool frame.
import assert from 'node:assert/strict';
import { readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { ChatReleaseLookup } from '../../tools/examples/js/response_project_receipt.mjs';
import { loadSdk } from '../../tools/serve_protocol/sdk.mjs';

const cfg = JSON.parse(readFileSync(0, 'utf8'));
const { OpenAI } = loadSdk(cfg.sdk, cfg.version);
const abort = new AbortController();
const emit = data => console.log(JSON.stringify(data));
let count = 0, dropped = false;

async function observe(url, init) {
  assert.ok(++count <= cfg.allowance);
  const headers = new Headers(init.headers);
  assert.equal(init.method, 'POST');
  assert.equal(init.redirect, 'error');
  assert.equal(headers.get('x-stainless-retry-count'), '0');
  assert.equal(headers.get('openai-beta'), null);
  assert.equal(String(url), cfg.url + '/chat/completions');
  emit({ key: headers.get('idempotency-key'), body: JSON.parse(init.body), retries: 0 });
  const reply = await fetch(url, init);
  emit({ http: reply.status, mime: reply.headers.get('content-type') });
  assert.equal(reply.status, 200);
  if (cfg.action === 'drop' && count === 2) {
    await reply.body.cancel();
    dropped = true;
    throw new Error('test lost answer body');
  }
  if (cfg.action !== 'cut') return reply;
  const raw = Buffer.from(await reply.arrayBuffer());
  assert.ok(raw.length < 65536 && raw.includes('[DONE]'));
  const match = /\r?\n\r?\n/.exec(raw.toString('latin1'));
  const partial = new ReadableStream({
    start(controller) { controller.enqueue(raw.subarray(0, match.index + match[0].length)); },
    async pull() {
      for (let i = 0; statSync(join(cfg.path, 'received')).size === 32; i++) {
        assert.ok(i < 400);
        await delay(10);
      }
      abort.abort();
    },
  });
  return new Response(partial, { headers: reply.headers });
}

const client = new OpenAI({ baseURL: cfg.url, apiKey: cfg.token, timeout: 32000,
  maxRetries: 2, fetch: observe });
const job = new ChatReleaseLookup(cfg.path, client, cfg.settings);
try {
  const proof = await job[cfg.action === 'cut' ? 'start' : 'resume']({
    capabilities: cfg.caps, signal: abort.signal });
  assert.ok(['resume', 'local'].includes(cfg.action));
  emit({ proof });
} catch (error) {
  if (dropped && count === 2) emit({ interruption: 'drop' });
  else if (abort.signal.aborted && error.name === 'AbortError') emit({ interruption: 'cut' });
  else throw error;
}
