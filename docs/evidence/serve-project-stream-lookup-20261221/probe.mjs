/** The installed SDK owns the transport. The real store receives the original bytes. */
import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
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
    const [cut, kind] = key.split('/');
    const { call, answer, options, caps, frames } = structuredClone(sample);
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
          assert.equal(target.pathname, '/v1/responses/' + answer.id);
          methods.push('get');
          return Response.json(answer);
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
        if (!body.stream) return Response.json({ ...call, metadata: body.metadata });
        assert.deepEqual(body.text.format.schema, body.tools[0].output_schema);
        assert.equal(body.input[0].call_id, call.output[0].call_id);
        assert.deepEqual(JSON.parse(body.input[0].output), { publication_revision: 792 });
        answer.metadata = body.metadata;
        for (const frame of frames) if (frame.response) frame.response.metadata = body.metadata;
        const records = frames.map(e => 'event: ' + e.type + '\r\ndata: ' + JSON.stringify(e) + '\r\n\r\n');
        let wire;
        if (body.q4t_replay_only) wire = records.join('');
        else if (kind === 'lost') throw new TypeError('fixture');
        else if (kind === 'http') {
          return Response.json({ error: { code: 'lookup_refused', message: 'conflict' } }, { status: 409 });
        } else wire = records.slice(0, Number(cut)).join('') + fault;
        return new Response(wire, { headers: { 'content-type': 'text/event-stream' } });
      } });
    const tmp = mkdtempSync(join('.q4t-work', 'release-test-'));
    const directory = resolve(tmp, 'operation');
    try {
      const run = (action = 'resume') => new ResponsesReleaseLookup(directory, sdk,
        { ...options, structured: true, beta })[action]({ capabilities: caps });
      let proof, first;
      try {
        proof = await run('start');
        first = 'completed';
      } catch (error) {
        first = error instanceof ReleaseLookupError ? error.code : error.constructor.name;
        if (error instanceof ReleaseLookupError) assert.ok(!error.message.includes('private notice'));
        if (kind === 'http') {
          assert.equal(error.status, 409);
          assert.equal(error.code, 'lookup_refused');
        }
        if (kind === 'lost') assert.equal(first, 'APIConnectionError');
      }
      assert.deepEqual(methods, ['call', 'answer']);
      const saved = readFileSync(join(directory, 'result'));
      const final = existsSync(join(directory, 'final'));
      const known = existsSync(join(directory, 'answer-id'));
      assert.equal(final, kind === 'clean');
      assert.equal(known, cut !== '0');
      if (!final) proof = await run();
      assert.deepEqual(await run(), proof);
      assert.equal(proof.response_id, answer.id);
      assert.equal(proof.publication_revision, 792);
      assert.deepEqual(readFileSync(join(directory, 'result')), saved);
      assert.deepEqual(methods, ['call', 'answer', ...(final ? [] : [known ? 'get' : 'lookup'])]);
      rows[key] = { first, known, final, methods, revision: proof.publication_revision };
    } finally {
      rmSync(tmp, { force: true, recursive: true });
    }
  }
}
console.log(JSON.stringify({ tag: 'node-' + version, groups }));
