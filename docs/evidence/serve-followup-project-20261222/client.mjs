import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [root,pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const api = await import(pathToFileURL(resolve(root,'tools/serve_responses/tool_input_recovery.mjs')));
const sample = JSON.parse(readFileSync(0,'utf8'));
const node = {};
for (const route of ['id','key']) for (const selector of ['normal','beta']) {
  for (const name of ['control','defaults','defaults-page','values','headers-page','environment-initial','environment','environment-page','lost']) {
    delete process.env.OPENAI_CUSTOM_HEADERS;
    const row = structuredClone(sample), trace = [];
    const source = row.source, values = ['first'];
    const fields = {'OpenAI-Project':'original','x-scope':name==='values'?values:'first'};
    const defaults = name==='headers-page'?new Headers(fields):fields;
    const client = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/record/v1',maxRetries:2,
      project:'original',defaultHeaders:defaults,fetch:async (url,opts) => {
        const u = new URL(url), h = new Headers(opts.headers);
        assert.equal(u.host,'q4t.invalid');
        assert.equal(h.get('authorization'),'Bearer fixture');
        assert.ok(trace.length<5);
        trace.push([opts.method,u.pathname+u.search,h.get('idempotency-key'),
          opts.body ? JSON.parse(opts.body) : null,h.get('openai-project'),h.get('x-scope'),h.get('x-transport')]);
        if (trace.length===(name.endsWith('page')?3:1)) {
          if (name.startsWith('defaults')) {
            fields['OpenAI-Project']='other';
            fields['x-scope']='second';
          } else if (name==='values') values[0]='second';
          else if (name==='headers-page') defaults.set('x-scope','second');
          else if (['environment','environment-page'].includes(name)) process.env.OPENAI_CUSTOM_HEADERS='X-Transport: other';
        }
        if (trace.length===4 && name==='lost') throw new TypeError('lost');
        return Response.json(trace.length===1?row.reply:row.pages[trace.length-2],{headers:{'x-should-retry':'true'}});
      }});
    if (name==='environment-initial') process.env.OPENAI_CUSTOM_HEADERS='X-Transport: other';
    const options = {request:source.request,responseId:source.resource.id,before:row.before,submissionTargets:row.proof,
      toolHistory:source.history,mcpDecisions:source.review,beta:selector==='beta',limit:row.limit,maxPages:row.budget};
    const read = route==='id'?api.readToolFollowup:api.recoverToolFollowup;
    let status = 'delivered';
    try {
      const result = await read(client,source.resource,new Map(Object.entries(source.results)),row.body,
        {...options,...(route==='id'?{followupId:row.rid}:{key:row.key,capabilities:row.capabilities})});
      assert.equal(result.id,row.rid);
      assert.equal(result.status,'completed');
    } catch (error) {
      if (!(error instanceof OpenAI.APIConnectionError) || name!=='lost') throw error;
      status='lost';
    }
    node[[route,selector,name].join('/')]=[status,trace];
  }
}
console.log(JSON.stringify({version,node}));
