// Offline check of actual, redacted HTTP bodies using the Node reader.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {gunzipSync} from 'node:zlib';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const client = await import(pathToFileURL(resolve(process.argv[2], 'tools/serve_responses/stream_client.mjs')));
const live = JSON.parse(gunzipSync(readFileSync(new URL('thor.json.gz', import.meta.url))));
const rows = Object.fromEntries(live.requests.map(r => [r.name, r]));
for (const label of ['allow','deny']) {
  const {request,response} = rows[label+'-parent'];
  const [_,fn,,proposal] = response.output;
  const results = new Map([[fn.call_id,String(live.revision)]]);
  const options = {request,responseId:response.id,mcpDecisions:[{proposal,approve:label==='allow'}]};
  const body = rows[label+'-submission'].request;
  assert.deepEqual(client.verifiedResponseToolSubmission(response,results,body,options),body);
  if (label==='allow') {
    assert.throws(() => client.verifiedResponseToolSubmission(response,new Map(),rows.missing.request,
      {...options,confirmedCallIds:[fn.call_id]}), /synchronous/);
  }
  const other = rows[(label==='allow'?'deny':'allow')+'-submission'];
  assert.throws(() => client.verifiedResponseToolSubmission(response,results,other.request,options),
    client.ResponseStreamProtocolError);
  for (const mode of ['submission','get','replay']) {
    const value = rows[label+'-'+mode].response;
    assert.equal(client.readResponseResource(value,{request:body,responseId:value.id,
      mcpApprovalRequests:[proposal]}),value);
  }
}
console.log('Node: 2 submissions, 2 cross-parent controls, 1 sibling control, 6 receipts');
