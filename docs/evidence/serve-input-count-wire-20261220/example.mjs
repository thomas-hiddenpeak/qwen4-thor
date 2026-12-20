// Run the manual's .mts example directly from a private directory with Node 24.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {gunzipSync} from 'node:zlib';
import OpenAI from 'openai';
import {continueCompact} from './types.mts';

const {wire} = JSON.parse(gunzipSync(readFileSync(process.argv[2])));
let total = 0;
for (const mode of ['key', 'workload']) {
  const auth = mode === 'key' ? {apiKey:'fixture'} : {workloadIdentity:{
    identityProviderId:'fixture', serviceAccountId:'fixture',
    provider:{tokenType:'jwt', getToken:async ()=>'fixture'}}};
  for (const variant of ['standard', 'beta']) {
    const {model, input} = JSON.parse(wire[variant+'.request']);
    const beta = variant === 'beta';
    const compact = '/v1/responses/compact' + (beta ? '?beta=true' : '');
    const next = '/v1/responses';
    const raw = wire[variant+'.wire'];
    const {output} = JSON.parse(raw);
    for (const scenario of ['ok', 'rejected', 'auth', 'lost', 'next-auth', 'next-lost']) {
      const trace = [];
      const client = new OpenAI({...auth, baseURL:'https://q4t.invalid/v1', maxRetries:2,
        fetch:async (url, options) => {
          const {pathname, search} = new URL(url);
          if (pathname === '/oauth/token') return Response.json({access_token:'fixture', expires_in:3600});
          trace.push([pathname+search, options.method, options.redirect, JSON.parse(options.body)]);
          const stage = pathname === next ? 'next-' : '';
          if (scenario === stage+'auth') return Response.json({error:{code:'auth'}}, {status:401});
          if (scenario === stage+'lost') throw new Error('Lost reply');
          if (stage) return Response.json({id:'offline'});
          return new Response(raw, {status:scenario === 'rejected' ? 206 : 200,
            headers:{'content-type':'application/json'}});
        }});
      const attempt = continueCompact(client, model, input, beta);
      if (scenario === 'ok') {
        const result = await attempt;
        assert.deepEqual(result.answer, {id:'offline'});
        assert.deepEqual(result.ids, output.filter(v => v.type === 'message' && v.role === 'user').map(v => v.id));
      } else if (scenario === 'rejected') {
        await assert.rejects(attempt, /Invalid recovery HTTP response/);
      } else if (scenario.endsWith('auth')) {
        await assert.rejects(attempt, e => e.status === 401);
      } else {
        await assert.rejects(attempt, OpenAI.APIConnectionError);
      }
      const expected = [[compact, 'POST', 'error', {model, input}]];
      if (scenario === 'ok' || scenario.startsWith('next-')) {
        expected.push([next, 'POST', 'error', {model, input:output, store:false}]);
      }
      assert.deepEqual(trace, expected);
      assert.equal(client.maxRetries, 2);
      total++;
    }
  }
}
console.log(total, 'manual scenarios passed');
