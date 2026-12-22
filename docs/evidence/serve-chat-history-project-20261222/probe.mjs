import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const pkg=process.argv[2];
const {default:OpenAI}=await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version}=JSON.parse(readFileSync(resolve(pkg,'package.json')));
const {ChatClient,ProtocolError}=await import(pathToFileURL(resolve('tools/examples/js/chat_client.mjs')));
const data=JSON.parse(readFileSync(0,'utf8')), id=data.detail.id, records={};
for (const route of ['turn','messages']) {
  const turn=route==='turn';
  for (const when of (turn?[0,1,2]:[0,1])) for (const name of [...data.shared,...data.node]) {
    delete process.env.OPENAI_CUSTOM_HEADERS;
    delete process.env.OPENAI_ORG_ID;
    const sent=[], plan=turn?[[200,data.detail],...data.pages]:data.pages;
    const send=async(url,init,channel='original')=>{
      const h=new Headers(init.headers),i=sent.length;
      assert.equal(init.method,'GET');
      assert.equal(init.redirect,'error');
      assert.ok(!init.body && !h.has('idempotency-key') && i<plan.length);
      sent.push([url.toString(),h.get('authorization')==='Bearer fixture',channel,
        h.get('openai-organization'),h.get('x-scope')]);
      if (i===when) {
        if (name==='prefix') api.baseURL='https://fixture.invalid/other/v1';
        if (name==='transport') api.fetchImpl=(u,opts)=>send(u,opts,'late');
        if (name==='org') process.env.OPENAI_ORG_ID='other';
        if (name==='custom') process.env.OPENAI_CUSTOM_HEADERS='X-Scope: next';
      }
      if (name==='lost' && i===plan.length-1) throw new TypeError('lost');
      const [status,value]=plan[i];
      const tag=name==='wrong-tag' && i===plan.length-1?'b'.repeat(32):data.tag;
      return Response.json(value,{status,headers:{'X-Q4T-Chat-History':tag}});
    };
    const api=new ChatClient(OpenAI,{baseURL:'https://fixture.invalid/project/v1',
      apiKey:'fixture',timeoutMs:15000,fetchImpl:send});
    const options={pageSize:4,expectedCount:6,expectedHistoryId:data.tag,shrinkOnPressure:true};
    let verdict='ok';
    try {
      const value=turn?await api.storedTurn(id,data.body,options):await api.storedMessages(id,options);
      if (turn) assert.equal(value.historyId,data.tag);
      assert.deepEqual(turn?value.messages:value,data.body.messages);
    } catch(error) {
      if (name==='wrong-tag' && error instanceof ProtocolError && error.message.includes('history changed'))
        verdict='rejected';
      else if (name==='lost' && error instanceof OpenAI.APIConnectionError) verdict='lost';
      else if (['org','custom'].includes(name) &&
          [error,error.cause].some(e=>e instanceof ProtocolError && e.message==='stored Chat request headers changed'))
        verdict='stopped';
      else throw error;
    }
    records[[route,when,name].join('/')]=[verdict,sent];
  }
}
console.log(JSON.stringify([version,records]));
