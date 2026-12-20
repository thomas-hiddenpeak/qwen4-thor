import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [source,pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const reader = await import(pathToFileURL(resolve(source,'stream_client.mjs')));
const writer = await import(pathToFileURL(resolve(source,'write_client.mjs')));
const rows = JSON.parse(readFileSync(0,'utf8'));
const plain = {'X-Project':'original'};
const multiHeader = {'oPeNaI-bETa':'responses_multi_agent=v1'};
const headers = {...plain,...multiHeader};
const node = {};
for (const [mode,defaults] of Object.entries({clean:plain, sdk:headers, headers:new Headers(headers),
  map:new Map(Object.entries(headers)), array:Object.entries(headers)})) {
  let sent;
  const client = new OpenAI({
    apiKey:'fixture', baseURL:'https://fixture.invalid/gateway/v1', maxRetries:2,
    defaultHeaders:defaults, fetch:async (url,init) => {
      const u = new URL(url);
      assert.equal(u.origin,'https://fixture.invalid');
      assert.equal(u.hash,'');
      const h = new Headers(init.headers);
      assert.equal(h.get('x-project'),version==='6.34.0' && mode==='map' ? null : 'original');
      assert.equal(init.redirect,'error');
      sent.push([init.method, u.pathname, [...u.searchParams].sort(),
        h.has('openai-beta') ? [h.get('openai-beta')] : [], h.get('x-stainless-retry-count'),
        h.get('idempotency-key'), JSON.parse(init.body || '{}').q4t_replay_only ?? null]);
      return Response.json({error:{message:'fixture'}},{status:404});
    },
  });
  for (const row of rows) {
    const {action, beta, multi, id:responseId, body} = row;
    const args = {beta, multiAgent:multi};
    sent = [];
    try {
      if (action==='recover'||action==='stream') await reader.recoverStoredResponse(client,body,
        {...args,key:'sample',capabilities:row.capabilities});
      else if (action==='retrieve') await reader.retrieveStoredResponse(client,body,{...args,responseId});
      else if (action==='resume') await reader.resumeStoredResponse(client,body,
        {...args,cursor:new reader.ResponseStreamCursor(responseId,0)});
      else if (action==='cancel') await reader.cancelBackgroundResponse(client,body,{...args,responseId});
      else if (action==='items') await writer.readResponseInputPage(client,responseId,args);
      else if (action==='delete') await writer.deleteResponseOnce(client,row.target,{multiAgent:multi});
      else if (action==='count') await writer.countResponseInputTokens(client,body,{beta});
      else {
        const view = writer.singleWriteClient(client);
        if (action==='compact') await reader.readCompactWindow(view.post(row.target.slice(3),{body}));
        else {
          assert.equal(action,'create');
          const opts = {headers:multi ? multiHeader : {}};
          if (beta && view.beta?.responses) await view.beta.responses.create(body,opts);
          else if (beta) await view.post('/responses?beta=true',{body,...opts});
          else await view.responses.create(body,opts);
        }
      }
      assert.fail('Expected an HTTP error or selector conflict');
    } catch (e) {
      if (e instanceof OpenAI.APIConnectionError) throw new Error(mode+row.name, {cause:e.cause});
      if (e instanceof OpenAI.NotFoundError) assert.equal(sent.length,1);
      else {
        assert.ok(e instanceof TypeError || e instanceof reader.ResponseStreamProtocolError, String(e));
        assert.match(e.message,/OpenAI-Beta/);
        assert.equal(sent.length,0);
      }
    }
    assert.equal(client.maxRetries,2);
    assert.equal(new Headers(client._options.defaultHeaders).has('openai-beta'),mode!=='clean');
    node[mode+'/'+row.name] = sent;
  }
}
console.log(JSON.stringify({version,node}));
