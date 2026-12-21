import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [root,plan] = process.argv.slice(2);
const clientFile = 'tools/serve_responses/stream_client.mjs';
const { readResponseTerminal, ResponseStreamCursor } = await import(pathToFileURL(resolve(root,clientFile)));
const sdks = JSON.parse(readFileSync(plan));
const results = {};
for (const tag of ['node-6.34.0','node-7.47.0']) {
  const pkg = sdks[tag];
  const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
  assert.equal('node-'+JSON.parse(readFileSync(resolve(pkg,'package.json'))).version, tag);
  const receipts = results[tag] = [];
  for (const status of [200,307,429,503]) {
    const reads = [];
    const responseId = 'resp_file';
    const client = new OpenAI({baseURL:'https://q4t.invalid/v1',apiKey:'fixture',maxRetries:2,
      fetch: async (url,request) => {
        const u = new URL(url);
        assert.equal(u.origin,'https://q4t.invalid');
        assert.equal(u.pathname,'/v1/responses/'+responseId);
        assert.deepEqual([...u.searchParams], [['include[]','file_search_call.results']]);
        assert.equal(request.method,'GET');
        assert.equal(request.redirect,'error');
        assert.equal(new Headers(request.headers).get('x-stainless-retry-count'),'0');
        reads.push([request.method,request.redirect]);
        assert.equal(reads.length,1);
        return Response.json(status === 200 ? {
          object:'response',id:responseId,status:'completed',output:[],store:true,metadata:{},
        } : {error:{message:'stop'}}, {status,headers:status === 307 ? {location:'/elsewhere'} : {}});
      }});
    const retrievalInclude = ['file_search_call.results'];
    const retrieveStored = id => client.responses.retrieve(id, {include:retrievalInclude}, {
      maxRetries:0, fetchOptions:{redirect:'error'},
    });
    const request = {input:'Q',store:true,stream:true};
    const cursor = new ResponseStreamCursor();
    const stream = [{type:'response.created',response:{id:responseId},sequence_number:0}];
    const read = readResponseTerminal(stream, {request,cursor,retrievalInclude,retrieveStored});
    if (status === 200) assert.equal((await read).id,responseId);
    else await assert.rejects(read, error => error.status === status);
    assert.equal(reads.length,1);
    assert.equal(cursor.sequence_number,0);
    assert.equal(cursor.terminal,false);
    receipts.push({status,reads,sequence:cursor.sequence_number});
  }
}
console.log(JSON.stringify(results,null,2));
