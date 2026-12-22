import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const pkg=process.argv[2];
const {default:OpenAI}=await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version}=JSON.parse(readFileSync(resolve(pkg,'package.json')));
const {readContainerVisibility}=await import(pathToFileURL(resolve('tools/serve_responses/write_client.mjs')));
const {iterFilePages}=await import(pathToFileURL(resolve('tools/serve_responses/files_client.mjs')));
const data=JSON.parse(readFileSync(0,'utf8'));
const node={};
for (const route of ['container','files']) {
  const row=data[route];
  for (const name of [...data.shared,...data.node,...(route==='files'?data.reduce:[])]) {
    delete process.env.OPENAI_CUSTOM_HEADERS;
    const trace=[], seen=[], values=['first'];
    const fault=name.replace(/^reduce-/,'');
    const defaults={'x-scope':fault==='values'?values:'first'};
    let issued=0;
    const client=new OpenAI({apiKey:fault==='dynamic'?async ()=>'value-'+(++issued):'fixture',
      project:'original',organization:'one',baseURL:'https://q4t.invalid/record/v1',defaultHeaders:defaults,
      maxRetries:2,fetch:async (url,options)=>{
        const u=new URL(url),h=new Headers(options.headers), number=trace.length+1;
        assert.equal(options.method,'GET');
        assert.equal(options.redirect,'error');
        assert.ok(number<=row.plan.length && !options.body && !h.has('idempotency-key'));
        assert.equal(h.get('x-stainless-retry-count'),'0');
        const expected=fault==='dynamic'?'value-'+number:'fixture';
        trace.push([u.host,u.pathname+u.search,h.get('authorization')==='Bearer '+expected,
          h.get('openai-project'),h.get('openai-organization'),h.get('x-scope'),h.get('x-late')]);
        if (number===(name.startsWith('reduce-')?2:1)) {
          if (['key','all'].includes(fault)) client.apiKey='other';
          if (['base','all','dynamic'].includes(fault)) client.baseURL='https://other.invalid/next/v1';
          if (['owner','all'].includes(fault)) client.project=client.organization='other';
          if (['headers','all'].includes(fault)) defaults['x-scope']='other';
          if (fault==='values') values[0]='other';
          if (fault==='environment') process.env.OPENAI_CUSTOM_HEADERS='X-Late: other';
        }
        if (number===2 && fault==='lost') throw new TypeError('lost');
        const [status,body]=row.plan[number-1];
        return new Response(body,{status,headers:{'content-type':'application/json','x-should-retry':'true'}});
      }});
    if (fault==='initial') process.env.OPENAI_CUSTOM_HEADERS='X-Late: other';
    let status='ok';
    try {
      if (route==='container') {
        const result=await readContainerVisibility(client,row.key);
        assert.deepEqual(result,row.expected);
        seen.push(result.id);
      } else {
        for await (const page of iterFilePages(client,row.query)) seen.push(page.last_id);
      }
    } catch (error) {
      if (!(error instanceof OpenAI.APIConnectionError) || fault!=='lost') throw error;
      status='lost';
    }
    node[route+'/'+name]=[status,seen,trace];
  }
}
console.log(JSON.stringify({version,node}));
