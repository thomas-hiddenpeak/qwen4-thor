import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [root, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const api = await import(pathToFileURL(resolve(root, 'tools/serve_responses/stream_client.mjs')));
const cases = JSON.parse(readFileSync(0, 'utf8'));
const node = {};

for (const beta of [false, true]) {
  for (const [label, row] of Object.entries(cases)) {
    const { request, payload, offset } = row;
    const stream = offset != null;
    const responseId = (stream ? payload.at(-1).response : payload).id;
    const cursor = new api.ResponseStreamCursor(responseId);
    if (stream) {
      await assert.rejects(api.readResponseTerminal(cases['cut-1'].payload.slice(0, offset), { request, cursor }),
        /before a terminal/);
      assert.equal(cursor.sequence_number, Math.min(offset-1, 1));
      assert.equal(cursor.terminal, false);
    }
    const sent = [];
    const client = new OpenAI({apiKey:'fixture', baseURL:'https://q4t.invalid/v1', maxRetries:0,
      fetch: async (url, options) => {
        const u = new URL(url);
        assert.equal(u.pathname, '/v1/responses/'+responseId);
        assert.equal(new Headers(options.headers).get('openai-beta'), 'responses_multi_agent=v1');
        assert.equal(options.method, 'GET');
        assert.equal(sent.length, 0);
        sent.push(u.href);
        if (!stream) return Response.json(payload);
        const after = Number(u.searchParams.get('starting_after'));
        assert.equal(after, cursor.sequence_number);
        const raw = payload.slice(after+1).map(v=>'event: '+v.type+'\ndata: '+JSON.stringify(v)+'\n\n').join('');
        return new Response(raw, {headers:{'content-type':'text/event-stream'}});
      }});
    let outcome;
    try {
      const options = {multiAgent:true, beta};
      const resource = stream ? await api.resumeStoredResponse(client, request, {...options, cursor}) :
        await api.retrieveStoredResponse(client, request, {...options, responseId});
      const opts = {request, responseId, retrievalInclude:[]};
      const calls = api.responseClientCalls(resource, opts);
      assert.equal(calls.length, 1);
      assert.equal(calls[0].name, 'multi_agent_list_agents');
      assert.equal(calls[0].input, 'READ docs/MODEL.md 1 3');
      assert.deepEqual(api.responseToolOutputs(resource, new Map([[calls[0].call_id, row.result.output]]), opts),
        [row.result]);
      outcome = 'accepted';
    } catch (err) {
      if (!(err instanceof api.ResponseStreamProtocolError)) throw err;
      outcome = err.message;
    }
    node[label+'/'+Number(beta)] = [outcome, cursor.sequence_number, cursor.terminal, sent];
  }
}
console.log(JSON.stringify({version, node}));
