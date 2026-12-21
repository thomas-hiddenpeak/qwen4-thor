/** Read the same public projections with the Node SDK and a private transport. */
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const pages = await import(pathToFileURL(resolve(process.argv[4], 'tools/serve_responses/write_client.mjs')));

const [root, pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const api = await import(pathToFileURL(resolve(root, 'tools/serve_responses/stream_client.mjs')));
const auth = { key: Buffer.from(Array.from({length: 32}, (_, i) => i)), scope: 'fixture/project' };
const node = {};
cases: for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const { route, origin, rid, request, beta, edit } = row;
  let calls = 0;
  const client = new OpenAI({
    apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (target, init) => {
      const url = new URL(target);
      const [path, query, data] = row.plan[calls++];
      assert.equal(init.method, 'GET');
      assert.equal(new Headers(init.headers).get('x-stainless-retry-count'), '0');
      assert.equal(url.origin + url.pathname, 'https://q4t.invalid' + path);
      const params = [...url.searchParams].map(([k, v]) => [k.replace(/\[\]$/, ''), v]);
      assert.deepEqual(params.sort(), Object.entries(query).sort());
      if ((['raw-get', 'raw-stream'].includes(edit) && path.endsWith(rid)) ||
          (edit === 'raw-page' && calls === row.items.length)) {
        const raw = typeof data === 'string' ? data : JSON.stringify(data);
        const exact = raw.replaceAll(/"retry":\s*0\.5/g, '"retry":0.50000000000000001');
        assert.notEqual(exact, raw);
        const mime = typeof data === 'string' ? 'text/event-stream' : 'application/json';
        return new Response(exact, { headers: { 'content-type': mime } });
      }
      return typeof data === 'string' ?
        new Response(data, { headers: { 'content-type': 'text/event-stream' } }) : Response.json(data);
    },
  });
  const records = [], processedIds = [];
  for (const item of row.items) {
    const select = { include: ['message.output_text.logprobs'] };
    const opts = { ...select, processedIds, order: 'asc', limit: 1 };
    let entry;
    try {
      entry = route === 'item' ? await pages.readConversationItem(client, 'conv_q', item.id, select) :
      route === 'page' ? (await pages.readConversationItemPage(client, 'conv_q', opts)).data[0] :
      (await pages.readResponseInputPage(client, origin.previous_response_id, {...opts, beta})).data[0];
    } catch (e) {
      if (edit !== 'raw-page' || item.type !== 'mcp_call' || e.message !== 'Inexact MCP history error') throw e;
      assert.equal(calls, row.items.length);
      assert.deepEqual(processedIds, records.map(record => record.id));
      node[name] = [e.message, null, false, 0, null];
      continue cases;
    }
    assert.deepEqual(entry, item);
    assert.equal(records.length, processedIds.length);
    records.push(entry);
    processedIds.push(entry.id);
  }
  assert.equal(calls, records.length);
  const toolHistory = { inherited: { ...origin, items: records } };
  let cursor = new api.ResponseStreamCursor(rid), token, state, value;
  try {
    if (request.stream) {
      await assert.rejects(api.readResponseTerminal(row.prefix, { request, cursor, toolHistory }),
        /before a terminal/);
      assert.equal(cursor.sequence_number, 0);
      token = cursor.checkpoint(auth);
      cursor = api.ResponseStreamCursor.fromCheckpoint(token, { responseId: rid, ...auth });
      if (edit === 'owner') toolHistory.inherited[Object.keys(origin)[0]] = 'different';
      if (edit === 'number') records[0].content[0].logprobs[0].logprob = -0.75;
      value = await api.resumeStoredResponse(client, request, { beta, cursor, toolHistory });
    } else {
      value = await api.retrieveStoredResponse(client, request, { beta, responseId: rid, toolHistory });
    }
  } catch (problem) {
    if (!(problem instanceof api.ResponseStreamProtocolError)) throw problem;
    assert.equal(problem.response_id, rid);
    state = problem.message;
    if (token) assert.equal(cursor.checkpoint(auth), token);
  }
  if (value) {
    assert.equal(value.id, rid);
    assert.deepEqual(api.responseClientCalls(value, { request, toolHistory }), []);
    state = value.status;
  }
  node[name] = [state, cursor.sequence_number, cursor.terminal, calls-records.length,
    token ? createHash('sha256').update(token).digest('hex') : null];
}
console.log(JSON.stringify({version, node}));
