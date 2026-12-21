/** The installed SDK owns the transport. The real store receives the original bytes. */
import assert from 'node:assert/strict';
import { readdirSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { ReleaseLookupError, ResponsesReleaseLookup } from '../../../tools/examples/js/response_project_receipt.mjs';

const pkg = resolve(process.argv[2]);
const { default: OpenAI } = await import(pathToFileURL(join(pkg, 'index.mjs')));
const { version } = JSON.parse(readFileSync(join(pkg, 'package.json')));
const sample = JSON.parse(readFileSync(0, 'utf8'));
const groups = {};
for (const route of ['ordinary', 'beta']) {
  const beta = route === 'beta';
  const rows = groups['node/' + route] = {};
  for (const [key, fault] of Object.entries(sample.cases)) {
    const path = key.split('/')[0];
    const {call,answer,options,caps,frames} = structuredClone(fault.typed ? sample.typed : sample.plain);
    let recovered = false;
    const firstTurn = () => recovered ? call : {...call, output:fault.items};
    const methods = [], sent = new Map();
    const sdk = new OpenAI({ baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture', maxRetries: 2,
      fetch: async (url, init) => {
        const target = new URL(url);
        assert.equal(target.origin, 'https://q4t.invalid');
        assert.equal(target.search, beta ? '?beta=true' : '');
        assert.equal(init.redirect, 'error');
        const headers = new Headers(init.headers);
        assert.equal(headers.get('x-stainless-retry-count'), '0');
        if (init.method === 'GET') {
          assert.equal(target.pathname, '/v1/responses/' + call.id);
          assert.equal(headers.has('idempotency-key'),false);
          methods.push('get');
          return Response.json(firstTurn());
        }
        assert.equal(init.method, 'POST');
        assert.equal(target.pathname, '/v1/responses');
        const body = JSON.parse(init.body);
        const id = headers.get('idempotency-key');
        assert.equal(id, body.metadata.job + '-' + body.metadata.turn);
        if (body.q4t_replay_only) {
          assert.deepEqual(body, { ...sent.get(id), q4t_replay_only: true });
          methods.push('lookup');
        } else {
          assert.ok(!sent.has(id));
          sent.set(id, body);
          methods.push(body.metadata.turn);
        }
        if (!body.stream) {
          call.metadata = body.metadata;
          if (methods.length === 1) {
            if (path === 'lost') throw new TypeError('lost');
            if (path === 'poll') return Response.json({
              ...call, status:'in_progress', completed_at:null, usage:null, output:[],
            });
          }
          return Response.json(firstTurn());
        }
        if (fault.typed) assert.deepEqual(body.text.format.schema, body.tools[0].output_schema);
        else assert(!('text' in body));
        assert.equal(body.previous_response_id,call.id);
        assert.equal(body.input.length,1);
        assert.equal(body.input[0].call_id, call.output[0].call_id);
        assert.deepEqual(JSON.parse(body.input[0].output), { publication_revision: 792 });
        answer.metadata = body.metadata;
        for (const frame of frames) if (frame.response) frame.response.metadata = body.metadata;
        const records = frames.map(e => 'event: ' + e.type + '\r\ndata: ' + JSON.stringify(e) + '\r\n\r\n');
        const wire = records.join('');
        return new Response(wire, { headers: { 'content-type': 'text/event-stream' } });
      } });
    const tmp = mkdtempSync(join('.q4t-work', 'release-test-'));
    const directory = resolve(tmp, 'operation');
    try {
      const run = (action = 'resume') => new ResponsesReleaseLookup(directory, sdk,
        { ...options, structured: fault.typed, beta })[action]({ capabilities: caps });
      const stages = [];
      const attempt = async (action = 'resume') => {
        let proof;
        try {
          proof = await run(action);
        } catch (error) {
          stages.push(error instanceof ReleaseLookupError ? error.code : error.constructor.name);
          return;
        }
        assert.equal(proof.response_id,answer.id);
        assert.equal(proof.publication_revision,792);
        assert.equal(proof.call_id,call.output[0].call_id);
        stages.push('completed');
      };
      await attempt('start');
      if (path !== 'direct') await attempt();
      const state = readdirSync(directory).sort();
      recovered = true;
      await attempt();
      await attempt();
      rows[key] = {stages,methods,state};
    } finally {
      rmSync(tmp, { force: true, recursive: true });
    }
  }
}
console.log(JSON.stringify({ tag: 'node-' + version, groups }));
