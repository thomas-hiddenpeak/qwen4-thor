import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
const load = (...names) => import(pathToFileURL(resolve(...names)));
const { default: OpenAI } = await load(process.argv[3], "index.mjs");
const { recoverStoredResponse, responseClientCalls } =
  await load(process.argv[2], "tools/serve_responses/stream_client.mjs");
const version = JSON.parse(readFileSync(resolve(process.argv[3], "package.json"))).version;
const { token, mode, url, caps, key, body, raw } = JSON.parse(readFileSync(0, "utf8"));
const offline = url === "https://q4t.invalid/v1";
const abandon = mode === "abandon";
assert(abandon || mode === "node");
const row = { sdk: "node-" + version, pid: process.pid, mode, transport: offline ? "fixture" : "tls" };
const client = new OpenAI({ apiKey: token, baseURL: url, maxRetries: 0, timeout: 35000,
  fetch: async (target, init) => {
    assert.equal(row.path, undefined);
    assert.equal(init.method, "POST");
    assert([url + "/responses", url + "/responses?beta=true"].includes(String(target)));
    const hdr = new Headers(init.headers);
    assert.equal(hdr.get("idempotency-key"), key);
    assert.equal(hdr.get("x-stainless-retry-count"), "0");
    assert.deepEqual(JSON.parse(init.body), abandon ? body : { ...body, q4t_replay_only: true });
    const mime = body.stream ? "text/event-stream" : "application/json";
    const rep = offline ? new Response(raw, { headers: { "content-type": mime } })
                        : await globalThis.fetch(target, init);
    Object.assign(row, { method: init.method, path: String(target).split("/v1/")[1],
      key, body: init.body, retry: hdr.get("x-stainless-retry-count"),
      mime: rep.headers.get("content-type"), status: rep.status,
      request_id: rep.headers.get("x-request-id") });
    assert.equal(rep.status, 200);
    assert(row.mime.startsWith(mime));
    return rep;
  } });
if (abandon) {
  const reply = await client.responses.create(body, { headers: { "Idempotency-Key": key } }).asResponse();
  assert.equal(reply.bodyUsed, false);
  await reply.body.cancel();
  row.closed_unread = true;
} else {
  const resource = await recoverStoredResponse(client, body, { key, capabilities: caps });
  assert.equal(resource.status, "completed");
  const calls = responseClientCalls(resource, { request: body });
  assert.equal(calls.length, body.stream ? 0 : 1);
  row.selected = calls.map(c => c.call_id);
  row.resource = resource;
}
console.log(JSON.stringify(row));
