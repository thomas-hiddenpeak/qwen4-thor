// The built-in Fetch stack only talks to this process-local dispatcher.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {iterFilePages} = await import(pathToFileURL(resolve(root, 'tools/serve_responses/files_client.mjs')));
const {files, filtered} = JSON.parse(readFileSync(0, 'utf8'));
const results = [];
for (const config of ['clean','first','defaults','fragment','method','headers','signal']) {
  const sent = [];
  const dispatcher = {dispatch(opts, hooks) {
    assert.equal(String(opts.origin), 'https://q4t.invalid');
    const url = new URL(opts.path, opts.origin);
    assert.equal(opts.method,config==='method' ? 'DELETE' : 'GET');
    sent.push([url.pathname,Object.fromEntries(url.searchParams),opts.method]);
    assert.ok(sent.length <= 2);
    const shift = config==='first' && sent.length===1;
    const headers = shift ? ['location','/shifted'] : ['content-type','application/json'];
    hooks.onConnect(() => {});
    hooks.onHeaders(shift ? 307 : 200, headers.map(v => Buffer.from(v)), () => {}, '');
    if (!shift) hooks.onData(Buffer.from(url.pathname==='/shifted' || url.searchParams.has('purpose') ? filtered : files));
    hooks.onComplete([]);
    return true;
  }};
  const options = {dispatcher,redirect:'follow'};
  if (config==='method') options.method='DELETE';
  if (config==='headers') options.headers={'x-fixture':'1'};
  if (config==='signal') options.signal=new AbortController().signal;
  const client = new OpenAI({apiKey:'fixture',maxRetries:2,fetchOptions:options,
    baseURL:'https://q4t.invalid/tenant/v1'+(config==='fragment'?'#x':''),
    defaultQuery:config==='defaults'?{purpose:'evals'}:{}});
  const fetcher=client.fetchWithTimeout;
  let outcome;
  try {
    const pages=[];
    for await (const page of iterFilePages(client)) pages.push(page);
    assert.equal(pages.length,1);
    assert.deepEqual(pages[0],JSON.parse(['first','defaults'].includes(config)?filtered:files));
    outcome=pages[0].data.length;
  } catch (error) {
    if (error instanceof TypeError && /Unexpected SDK/.test(error.message)) outcome='rejected';
    else if (error instanceof OpenAI.APIConnectionError &&
             error.cause?.cause?.message==='unexpected redirect') outcome='redirect_error';
    else throw error;
  }
  assert.equal(client.maxRetries,2);
  assert.equal(client.fetchWithTimeout,fetcher);
  assert.equal(client.fetchOptions.redirect,'follow');
  results.push(['async','files',config,outcome,sent]);
}
console.log(JSON.stringify(results));
