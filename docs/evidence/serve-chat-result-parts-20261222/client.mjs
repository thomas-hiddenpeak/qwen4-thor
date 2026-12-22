import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [root,mode,pkg] = process.argv.slice(2);
const client = await import(pathToFileURL(resolve(root,'tools/examples/js/chat_client.mjs')));
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const observations = {}, sent = [];
let reply;
const sdk = new OpenAI({apiKey:'fixture',baseURL:'https://fixture.invalid/v1',maxRetries:0,
  fetch:async (input,options) => {
    const request = new Request(input,options);
    assert.equal(request.url,'https://fixture.invalid/v1/chat/completions');
    assert.equal(request.method,'POST');
    sent.push(await request.json());
    return Response.json(reply);
  }});
for (const [name,sample] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  const before = structuredClone(sample);
  reply = sample.reply;
  const turn = client.parseCompletion(reply,{preserveToolArguments:sample.error});
  const args = [sample.prefix,turn,sample.results];
  const append = sample.error ? client.appendToolErrors : client.appendToolResults;
  const native = {nativeTextParts:true};
  if (sample.error) assert.throws(() => client.appendToolResults(...args,
    ...(mode === 'new' ? [native] : [])),client.ProtocolError);
  const row = {};
  let assembled;
  for (const label of (mode === 'new' ? ['default','native'] : ['default'])) {
    try {
      assembled = append(...args,...(label === 'native' ? [native] : []));
      assert.deepEqual(assembled,sample.body.messages);
      row[label] = 'accepted';
    } catch (error) {
      if (!(error instanceof client.ProtocolError)) throw error;
      row[label] = 'rejected';
    }
  }
  if (row.native === 'accepted') {
    await sdk.chat.completions.create({model:sample.body.model,messages:assembled});
    assert.equal(sent.length,1);
    row.wire = sent.pop();
  }
  if (sample.pages) {
    row.read = client.restoreStoredMessages(sample.cid,sample.pages);
    assert.throws(() => client.restoreStoredMessages(sample.cid,sample.bad),client.ProtocolError);
    row.damaged = 'rejected';
  }
  assert.deepEqual(sample,before);
  observations[name] = row;
}
console.log(JSON.stringify({version,observations}));
