// Consume a real SDK stream and page responses from a bounded Fetch fixture.
import assert from 'node:assert/strict';
import { randomBytes } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [root, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const src = file => import(pathToFileURL(resolve(root, 'tools/serve_responses/' + file)));
const {toolFollowupBindings, resumeToolFollowup, readToolFollowup, recoverToolFollowup} = await src('tool_input_recovery.mjs');
const api = await src('stream_client.mjs');
const {verifiedProjectTitle,ProjectTitleMismatch} = await import(pathToFileURL(
  resolve(root,'tools/examples/js/response_project_title.mjs')));
const node = {};

for (const [name, original] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  for (const [beta, multiAgent] of [[false,false],[true,false],[false,true],[true,true]]) {
    const row = structuredClone(original), sent = [];
    const {source, body} = row;
    const results = new Map(Object.entries(source.results));
    const cursor = new api.ResponseStreamCursor();
    const auth = {key: randomBytes(32), scope: 'fixture/' + beta};
    let checkpoint;
    if (row.mode === 'resume') {
      const bindings = await toolFollowupBindings(source.resource, results, body, {
        multiAgent: true, request: source.request, responseId: source.resource.id, toolHistory: source.history,
        before: row.before, submissionTargets: row.proof, mcpDecisions: source.review,
        limit: row.limit, maxPages: row.budget, ...(row.parentReview ? {parentMcpApprovalRequests:row.parentReview} : {}), parentPromptVersion:row.issued ?? row.pv, followupPromptVersion:row.fv, followupPromptItems:row.promptItems});
      assert.deepEqual(bindings.promptVersion, row.fv);
      const history = {inherited:row.private ?? row.before,referenced_items:[...(row.promptItems ?? []),...(row.storedRefs ?? [])]};
      if (row.private) history.sealed_prefix = source.history.sealed_prefix;
      assert.deepEqual(bindings.toolHistory, history);
      assert.deepEqual(bindings.mcpApprovalRequests, source.review?.map(d => d.proposal));
      await assert.rejects(api.readResponseTerminal(row.prefix, {request: body, cursor, ...bindings}),
        /before a terminal/);
      assert.equal(cursor.sequence_number, row.after);
      assert.equal(cursor.response_id, row.rid);
      assert.equal(cursor.terminal, false);
      checkpoint = cursor.checkpoint(auth);
    }
    const client = new OpenAI({apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 2,
      fetch: async (url, options) => {
        const u = new URL(url), headers = new Headers(options.headers);
        assert.equal(u.origin, 'https://q4t.invalid');
        assert.equal(options.redirect, 'error');
        assert.equal(headers.get('authorization'), 'Bearer fixture');
        assert.equal(headers.get('openai-beta'), multiAgent ? 'responses_multi_agent=v1' : null);
        if (row.mode === 'key' && !sent.length) {
          assert.equal(options.method, 'POST');
          assert.equal(headers.get('idempotency-key'), row.key);
          assert.deepEqual(JSON.parse(options.body), {...body, q4t_replay_only: true});
        } else {
          assert.equal(options.method, 'GET');
          assert.ok(!options.body && !headers.has('idempotency-key') && sent.length < 10);
        }
        sent.push([options.method, u.pathname + u.search, headers.get('openai-beta')]);
        const index = (sent.length - 1) % row.calls;
        if (row.alter==='late-loss' && sent.length===row.calls) throw new Error('Lost last input page');
        const payload = index === 0 ? row.reply : row.pages[index - 1];
        if (typeof payload === 'string') return new Response(payload, {headers: {'content-type': 'text/event-stream'}});
        return Response.json(payload, {headers: {'x-should-retry': 'true'}});
      }});
    const options = {request: source.request, responseId: source.resource.id, before: row.before,
      submissionTargets: row.proof, toolHistory: source.history, mcpDecisions: source.review,
      beta, multiAgent, limit: row.limit, maxPages: row.budget, ...(row.parentReview ? {parentMcpApprovalRequests:row.parentReview} : {}), parentPromptVersion:row.pv, followupPromptVersion:row.fv, followupPromptItems:row.promptItems};
    const proof = {...options};
    let recover = readToolFollowup;
    if (row.mode === 'key') {
      recover = recoverToolFollowup;
      Object.assign(options, {key:row.key, capabilities:row.capabilities});
    } else {
      options.followupId = row.rid;
    }
    if (row.mode === 'resume') {
      recover = resumeToolFollowup;
      Object.assign(options, {checkpoint, checkpointKey: auth.key, checkpointScope: auth.scope});
    }
    let received = false, value;
    try {
      let bindings = await toolFollowupBindings(source.resource,results,body,proof);
      const reply = await recover(client, source.resource, results, body, options);
      received = true;
      assert.equal(reply.id, row.rid);
      assert.equal(reply.status, 'completed');
      const review = structuredClone(source.review[0]);
      if (row.alter==='missing-bindings') bindings = undefined;
      if (row.alter==='foreign-approval') bindings.mcpApprovalRequests[0].id = 'other';
      if (row.alter==='false-review') review.approve = false;
      if (row.alter==='changed-version') bindings.promptVersion.version = '4';
      value = verifiedProjectTitle(reply,{submitted:body,review,record:row.record,bindings,
        ...(row.mode === 'key' ? {} : {retrievalInclude: []})});
    } catch (error) {
      if (error instanceof ProjectTitleMismatch) value = 'unsupported-answer';
      else if (error instanceof OpenAI.APIConnectionError) value = 'lost';
      else if (error instanceof api.ResponseStreamProtocolError || error instanceof api.ResponseStreamError)
        value = 'invalid';
      else throw error;
    }
    assert.deepEqual(row, original);
    if (row.mode === 'resume') assert.equal(cursor.checkpoint(auth), checkpoint);
    node[Number(beta) + '' + Number(multiAgent) + '/' + name] = [value, received, sent];
  }
}
console.log(JSON.stringify({version, node}));
