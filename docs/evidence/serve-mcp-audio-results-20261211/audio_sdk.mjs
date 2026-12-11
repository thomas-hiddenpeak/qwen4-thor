import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {pathToFileURL} from 'node:url';

const [baseURL,version,path,loader]=process.argv.slice(2);
const {loadSdk}=await import(pathToFileURL(loader));
const {OpenAI}=loadSdk(path,version);
const client=new OpenAI({baseURL,apiKey:'replay-fixture',maxRetries:0,timeout:8000});
const rows={};
for (const name of ['wav','mp3']) {
  const response=await client.responses.create({model:'qwen3.8-flash-next',input:name});
  const calls=response.output.filter(x=>x.type==='mcp_call');
  assert.equal(calls.length,1);
  const [call]=calls;
  const {content}=JSON.parse(call.output);
  assert.equal(content.length,1);
  assert.equal(content[0].type,'audio');
  assert.equal(call.status,'completed');
  const audio=Buffer.from(content[0].data,'base64');
  assert.equal(audio.toString('base64'),content[0].data);
  rows[name]={response_id:response.id,call_id:call.id,source_format:content[0].mimeType,source_bytes:audio.length,
    public_source_sha256:createHash('sha256').update(audio).digest('hex'),answer:response.output_text,usage:response.usage.total_tokens};
}
const replay=await client.responses.create({model:'qwen3.8-flash-next',previous_response_id:rows.wav.response_id,input:'replay'});
rows.replay={previous_response_id:replay.previous_response_id,answer:replay.output_text};
rows.count=(await client.responses.inputTokens.count({model:'qwen3.8-flash-next',input:'count'})).input_tokens;
try {
  await client.responses.create({model:'qwen3.8-flash-next',input:'malformed'});
  throw new Error('Expected HTTP error');
} catch (error) {
  assert.equal(error.status,502);
  rows.malformed={status:error.status,code:error.code,exception:error.constructor.name};
}
const ok=await client.chat.completions.create({model:'qwen3.8-flash-next',messages:[{role:'user',content:'independent'}]});
rows.independent_chat=ok.choices[0].message.content;
process.stdout.write(JSON.stringify(rows));
