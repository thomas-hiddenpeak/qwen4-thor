/** Exercise both Node SDKs with a checked retrieval and a single-use byte stream. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [root, pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const reader = await import(pathToFileURL(resolve(root, 'tools/serve_responses/stream_client.mjs')));
const rows = JSON.parse(readFileSync(0, 'utf8'));
const node = {};
for (const [name, row] of Object.entries(rows)) {
  const {rid, body, beta} = row;
  const cursor = new reader.ResponseStreamCursor(rid);
  const reads = [], loss = new TypeError('intentional stream loss');
  let closed = 0;
  if (row.prefix.length) {
    await assert.rejects(reader.readResponseTerminal(row.prefix,{request:body,cursor}), /before a terminal/);
    assert.equal(cursor.sequence_number, 1);
  }
  const sdk = new OpenAI({baseURL:'https://q4t.invalid/v1',apiKey:'fixture',maxRetries:2,
    fetch: async (url,init) => {
      const u = new URL(url);
      assert.equal(u.origin, 'https://q4t.invalid');
      const params = row.lookup ? {} : {stream:'true'};
      if (row.lookup) {
        assert.equal(init.method,'POST');
        assert.equal(u.pathname,'/v1/responses');
        assert.deepEqual(JSON.parse(init.body),{...body,q4t_replay_only:true});
        assert.equal(new Headers(init.headers).get('idempotency-key'),'original-key');
      } else {
        assert.equal(init.method, 'GET');
        assert.ok(init.body == null);
        assert.equal(u.pathname, '/v1/responses/' + rid);
      }
      if (beta) params.beta = 'true';
      if (row.prefix.length) params.starting_after = '1';
      assert.deepEqual([...u.searchParams].sort(), Object.entries(params).sort());
      assert.equal(reads.length, 0);
      assert.equal(new Headers(init.headers).get('x-stainless-retry-count'), '0');
      reads.push(u.pathname + u.search);
      const chunks = [row.wire.slice(0,19),row.wire.slice(19)];
      const stream = new ReadableStream({
        pull(ctrl) {
          if (chunks.length) return ctrl.enqueue(new TextEncoder().encode(chunks.shift()));
          ++closed;
          if (row.drop) ctrl.error(loss);
          else ctrl.close();
        },
        cancel() { ++closed; },
      }, {highWaterMark:0});
      return new Response(stream, {headers:{'content-type':'text/event-stream'}});
    }});
  let info;
  try {
    const value = row.lookup ? await reader.recoverStoredResponse(sdk, body,
      {beta,key:'original-key',capabilities:row.capabilities,responseId:row.known ? rid : undefined}) : await reader.resumeStoredResponse(sdk, body, {cursor,beta});
    assert.equal(value.id, rid);
    const calls = reader.responseClientCalls(value,{request:body});
    info = [value.status, calls.map(c=>c.call_id), value.error?.code, value.error?.type, value.incomplete_details?.reason];
  } catch (exc) {
    if (exc instanceof reader.ResponseStreamProtocolError)
      info = [exc.name,exc.message,exc.response_id];
    else if (exc instanceof reader.ResponseStreamError)
      info = [exc.name,exc.code,exc.message,exc.param,exc.sequence_number,exc.response_id];
    else if (exc === loss || exc.cause === loss)
      info = ['lost',exc.constructor.name];
    else if (exc instanceof OpenAI.APIError)
      info = [exc.constructor.name,exc.code,exc.message,exc.param,exc.error?.sequence_number,exc.response_id];
    else throw exc;
  }
  assert.equal(reads.length,1);
  assert.equal(cursor.response_id,rid);
  node[name] = [reads[0],info,...(row.lookup ? [null,null] : [cursor.sequence_number,cursor.terminal]),closed];
}
console.log(JSON.stringify({tag:'node-'+version,node}));
