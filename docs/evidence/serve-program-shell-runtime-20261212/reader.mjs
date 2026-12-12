import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const p = JSON.parse(readFileSync(0,'utf8'));
const {default: OpenAI} = await import(pathToFileURL(resolve(p.sdk,'index.mjs')));
const sdk = new OpenAI({baseURL:p.base,apiKey:process.env.Q4T_SHELL_TEST_KEY,maxRetries:0,timeout:35000});
const events = [];
let id, program;
let count = 0;
for await (const item of await sdk.responses.retrieve(p.id,{stream:true,include_obfuscation:false})) {
  count++;
  if (item.type.startsWith('response.shell_call_output_content.')) events.push(item);
  if (item.type === 'response.completed') {
    id = item.response.id;
    const [parent, call, output, answer] = item.response.output;
    program = parent.call_id;
    if ([call.caller.caller_id, output.caller.caller_id, answer.call_id].some(v => v !== program))
      throw new Error('changed program caller');
  }
}
const version=JSON.parse(readFileSync(resolve(p.sdk,'package.json'))).version;
console.log(JSON.stringify({id,version,events,program,count}));
