// One real Node SDK call or explicit resume per process. Stop after the
// first complete creation event reaches the shared project directory.
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { ResponsesReleaseLookup } from '../../tools/examples/js/response_project_receipt.mjs';
import { loadSdk } from '../../tools/serve_protocol/sdk.mjs';

const cfg = JSON.parse(readFileSync(0, 'utf8'));
const { OpenAI, version } = loadSdk(cfg.sdk, cfg.version);
const abort = new AbortController();
const emit = data => console.log(JSON.stringify({ pid: process.pid, sdk: 'node-' + version, ...data }));
let count = 0, dropped = false, cut = false;

async function observe(url, init) {
  assert.ok(++count <= cfg.allowance);
  const target = new URL(url);
  const headers = new Headers(init.headers);
  assert.equal(init.redirect, 'error');
  assert.equal(headers.get('x-stainless-retry-count'), '0');
  assert.equal(headers.get('openai-beta'), null);
  assert.ok(target.href.startsWith(cfg.url + '/responses'));
  assert.equal(target.search, cfg.settings.beta ? '?beta=true' : '');
  const body = init.method === 'POST' ? JSON.parse(init.body) : null;
  emit({ method: init.method, path: target.pathname + target.search, retries: 0,
    key: headers.get('idempotency-key'), body });
  const reply = await fetch(url, init);
  emit({ http: reply.status, mime: reply.headers.get('content-type') });
  assert.equal(reply.status, 200);
  if (cfg.action === 'drop') {
    await reply.body.cancel();
    dropped = true;
    throw new Error('Simulate lost creation reply');
  }
  if (cfg.action !== 'cut' || !body?.stream) return reply;
  const reader = reply.body.getReader();
  let bytes = Buffer.alloc(0), end;
  do {
    const { value, done } = await reader.read();
    assert.ok(!done && bytes.length < 65536);
    bytes = Buffer.concat([bytes, value]);
    const match = /\r?\n\r?\n/.exec(bytes.toString('latin1'));
    if (match) end = match.index + match[0].length;
  } while (!end);
  assert.ok(bytes.subarray(0, end).includes('response.created'));
  const pin = join(cfg.path, 'answer-id');
  const partial = new ReadableStream({
    start(controller) { controller.enqueue(bytes.subarray(0, end)); },
    async pull() {
      for (let i = 0; !existsSync(pin); i++) {
        assert.ok(i < 500);
        await delay(10);
      }
      cut = true;
      abort.abort();
    },
    cancel() { return reader.cancel(); },
  });
  return new Response(partial, { headers: reply.headers });
}

const client = new OpenAI({ baseURL: cfg.url, apiKey: cfg.token, timeout: 25000,
  maxRetries: 2, fetch: observe });
const job = new ResponsesReleaseLookup(cfg.path, client, cfg.settings);
try {
  const proof = await job[cfg.action === 'drop' ? 'start' : 'resume']({
    capabilities: cfg.caps, signal: abort.signal });
  emit({ proof });
} catch (error) {
  if (dropped && count === 1) emit({ dropped });
  else if (cut && error.name === 'AbortError') {
    emit({ cut: JSON.parse(readFileSync(join(cfg.path, 'answer-id'))).value.id });
  } else if (error.name === 'ResponsePending') emit({ pending: error.status, rid: error.response_id });
  else throw error;
}
