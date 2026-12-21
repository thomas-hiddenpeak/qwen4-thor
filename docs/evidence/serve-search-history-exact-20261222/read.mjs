import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [root, pkg] = process.argv.slice(2);
const reader = await import(pathToFileURL(resolve(root, "tools/serve_responses/stream_client.mjs")));
const cases = JSON.parse(readFileSync(0, "utf8"));
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, "index.mjs")));
const { version } = JSON.parse(readFileSync(resolve(pkg, "package.json")));
const pages = await import(pathToFileURL(resolve(process.argv[4], "tools/serve_responses/write_client.mjs")));
const results = {};
for (const [name, row] of Object.entries(cases)) {
  const { rid, after, mode, body, beta, origin } = row;
  const reads = [];
  let fetched = false;
  const sdk = new OpenAI({ baseURL: "https://q4t.invalid/v1", apiKey: "fixture", maxRetries: 0,
    fetch: async (url, init) => {
      const u = new URL(url);
      assert.equal(init.method, "GET");
      assert.equal(u.origin, "https://q4t.invalid");
      if (!fetched) {
        fetched = true;
        const params = {order:"asc",limit:"20"};
        if (origin.conversation) assert.equal(u.pathname, "/v1/conversations/conv_docs/items");
        else {
          assert.equal(u.pathname, "/v1/responses/resp_earlier/input_items");
          if (beta) params.beta = "true";
        }
        assert.deepEqual([...u.searchParams].sort(), Object.entries(params).sort());
        assert.equal(new Headers(init.headers).get("x-stainless-retry-count"),"0");
        return new Response(row.page, {headers:{"content-type":"application/json"}});
      }
      assert.equal(u.pathname, "/v1/responses/" + rid);
      if (mode === "get") {
        // A concurrent change after submission must not affect this read.
        page.data.at(-1).tools[0].max_num_results = 0;
      }
      const stream = !reads.length && mode !== "get";
      assert.equal(reads.length, !stream && mode === "lookup" ? 1 : 0);
      const query = stream ? { stream: "true" } : {};
      query["include[]"] = "file_search_call.results";
      if (beta) query.beta = "true";
      if (stream && after !== null) query.starting_after = String(after);
      assert.deepEqual([...u.searchParams].sort(), Object.entries(query).sort());
      reads.push(stream);
      return new Response(stream ? row.wire : row.saved, { headers: {
        "content-type": stream ? "text/event-stream" : "application/json" } });
    } });
  const cursor = new reader.ResponseStreamCursor(rid, after);
  let stage = "read", value, outcome;
  const processedIds = [];
  let page;
  try {
    page = origin.conversation ?
      await pages.readConversationItemPage(sdk, origin.conversation, {order:"asc",exactFileSearch:true,processedIds}) :
      await pages.readResponseInputPage(sdk, origin.previous_response_id, {order:"asc",beta,exactFileSearch:true,processedIds});
  } catch (e) {
    if (e.message !== "Inexact file search history constraint") throw e;
    assert.ok(fetched && !processedIds.length && !reads.length);
    results[name] = [reads, "page/" + e.message, cursor.terminal, cursor.sequence_number];
    continue;
  }
  assert.ok(fetched && !processedIds.length);
  const toolHistory = {inherited: {...origin, items:page.data}};
  const retrievalInclude = ["file_search_call.results"];
  const options = { request: body, toolHistory, retrievalInclude };
  try {
    if (mode === "lookup") {
      const params = {include:retrievalInclude, ...(beta ? {beta:true} : {})};
      const events = await sdk.responses.retrieve(rid, { stream: true, ...params });
      value = await reader.readResponseTerminal(events, { cursor, ...options,
        retrieveStored: id => sdk.responses.retrieve(id, params) });
    } else if (mode === "get") {
      value = await reader.retrieveStoredResponse(sdk, body, { responseId: rid, beta, toolHistory, retrievalInclude });
    } else {
      value = await reader.resumeStoredResponse(sdk, body, { cursor, beta, toolHistory, retrievalInclude });
    }
    assert.equal(value.id, rid);
    assert.equal(value.status, "completed");
    assert.deepEqual(value.output[0].results, JSON.parse(row.saved).output[0].results);
    outcome = "delivered";
  } catch (exc) {
    assert.ok(exc instanceof reader.ResponseStreamProtocolError, name + " " + exc);
    assert.equal(exc.response_id, rid);
    outcome = stage + "/" + exc.message;
  }
  results[name] = [reads, outcome, cursor.terminal, cursor.sequence_number];
}
console.log(JSON.stringify({ tag: "node-" + version, node: results }));
