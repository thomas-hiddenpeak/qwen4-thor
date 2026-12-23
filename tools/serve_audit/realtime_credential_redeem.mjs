// Consume one issued grant with the official Realtime client. The bearer exists only in memory.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {setTimeout as sleep} from 'node:timers/promises';

const hash = value => createHash('sha256').update(value).digest('hex');
const meaning = text => /trad(?:e|es|ing)|transaction/i.test(text) &&
  /stagn|halt|standstill|stop|stall|froze|frozen|suspend|cease|slow|grind|ground/i.test(text);

function wave(pcm) {
  assert.ok(pcm.length > 9600 && pcm.length % 2 === 0);
  const header = Buffer.alloc(44);
  header.write('RIFF'); header.writeUInt32LE(36+pcm.length,4); header.write('WAVEfmt ',8);
  header.writeUInt32LE(16,16); header.writeUInt16LE(1,20); header.writeUInt16LE(1,22);
  header.writeUInt32LE(24000,24); header.writeUInt32LE(48000,28); header.writeUInt16LE(2,32);
  header.writeUInt16LE(16,34); header.write('data',36); header.writeUInt32LE(pcm.length,40);
  return Buffer.concat([header,pcm]);
}

async function main() {
  let input = '';
  for await (const part of process.stdin) {input += part; assert.ok(input.length < 18000);}
  const cfg = JSON.parse(input);
  if (cfg.check_budget_update) assert.equal(cfg.kind,'legacy');
  const endpoint = new URL(cfg.base);
  assert.deepEqual([endpoint.protocol,endpoint.hostname,endpoint.pathname],['https:','127.0.0.1','/v1']);
  const root = resolve(process.argv[2]);
  assert.equal(JSON.parse(readFileSync(resolve(root,'package.json'))).version,'7.47.0');
  const {default:OpenAI,toFile} = await import(pathToFileURL(resolve(root,'index.mjs')));
  const module = n => import(pathToFileURL(resolve(root,n)));
  const client = new OpenAI({baseURL:endpoint.href,apiKey:cfg.token,maxRetries:0,timeout:20000});
  const types = [];
  let size = 0, error, closeCode;
  const opts = {perMessageDeflate:false,followRedirects:false,handshakeTimeout:8000,maxPayload:4<<20};
  const model = 'qwen3.8-flash-next';
  const isTranslation = cfg.kind === 'translation';
  let connection;
  if (isTranslation) {
    const {OpenAIRealtimeTranslationWS} = await module('realtime/translations/ws.mjs');
    connection = await OpenAIRealtimeTranslationWS.create(client,{model:'gpt-realtime-translate'});
  } else {
    const {OpenAIRealtimeWS} = await module(cfg.kind === 'legacy' ? 'beta/realtime/ws.mjs' : 'realtime/ws.mjs');
    if (cfg.kind === 'transcription') opts.headers = {'OpenAI-Beta':'realtime=v1'};
    connection = new OpenAIRealtimeWS({...cfg.kind === 'transcription' ? {intent:'transcription'} : {model},options:opts},client);
  }
  connection.on('error',err => {error = err.error?.code || 'transport_error';});
  connection.socket.on('close',code => {closeCode=code;});
  connection.on('event',event => {
    size += Buffer.byteLength(JSON.stringify(event));
    if (size > (4<<20) || types.length >= 300) {error='event_limit'; connection.socket.terminate(); return;}
    types.push(event);
  });
  const events = kind => types.filter(e=>e.type===kind);
  async function wait(test) {
    const limit = Date.now()+85000;
    while (!test()) {
      if (error || closeCode !== undefined || Date.now() >= limit) throw new Error('Realtime event deadline');
      await sleep(12);
    }
  }
  try {
    await wait(()=>events('session.created').length===1);
    const session = events('session.created')[0].session;
    assert.ok(typeof session.id === 'string' && session.id);
    const receipt = {sdk:'node-7.47.0',issuer:cfg.issuer,kind:cfg.kind,session:session.id,
      secret_sha256:hash(cfg.token),business:cfg.business};
    if (cfg.kind==='standard' || cfg.kind==='legacy') {
      assert.equal(session.instructions,cfg.instructions);
      if (cfg.kind==='legacy') {
        assert.equal(session.temperature,.75); assert.deepEqual(session.modalities,['text']);
      } else assert.deepEqual(session.output_modalities,['text']);
      if (cfg.check_budget_update) {
        const effectiveFields = ['audio','max_output_tokens','output_modalities'];
        assert.ok(effectiveFields.every(key=>!(key in session)));
        assert.equal(session.max_response_output_tokens,64);
        connection.send({type:'session.update',session:{modalities:['text'],max_response_output_tokens:48}});
        await wait(()=>events('session.updated').length===1);
        const updated = events('session.updated')[0];
        assert.equal(updated.session.id,session.id);
        assert.equal(updated.session.max_response_output_tokens,48);
        assert.deepEqual(updated.session.modalities,['text']);
        assert.ok(effectiveFields.every(key=>!(key in updated.session)));
        Object.assign(receipt,{created_budget:session.max_response_output_tokens,
          updated_budget:updated.session.max_response_output_tokens,updated_event:updated.event_id});
      }
      receipt.instructions_sha256=hash(session.instructions);
      if (cfg.business) {
        connection.send({type:'conversation.item.create',item:{type:'message',role:'user',
          content:[{type:'input_text',text:'What is 6 times 7? Reply with only the number.'}]}});
        const response=cfg.kind==='legacy' ? {temperature:.6,max_response_output_tokens:48,modalities:['text']} :
          {max_output_tokens:48,output_modalities:['text']};
        if (cfg.check_budget_update) delete response.max_response_output_tokens;
        connection.send({type:'response.create',response});
        await wait(()=>events('response.done').length===1);
        const generated=events('response.done')[0].response;
        const answer=generated.output.filter(v=>v.type==='message').flatMap(v=>v.content)
          .filter(p=>p.type==='text'||p.type==='output_text').map(p=>p.text).join('').trim();
        assert.equal(generated.status,'completed'); assert.equal(answer,'42'); assert.ok(generated.usage.total_tokens>0);
        Object.assign(receipt,{answer,response:generated.id,usage_tokens:generated.usage.total_tokens});
      }
    } else if (cfg.kind==='transcription') {
      assert.equal(session.input_audio_format,'pcm16');
      assert.equal(session.input_audio_transcription.language,'zh');assert.equal(session.turn_detection,null);
      receipt.language='zh';
      if (cfg.business) {
        const bytes=readFileSync(cfg.clip);assert.equal(hash(bytes),cfg.clip_sha256);
        connection.send({type:'input_audio_buffer.append',audio:bytes.toString('base64')});
        connection.send({type:'input_audio_buffer.commit'});
        await wait(()=>events('conversation.item.input_audio_transcription.completed').length===1);
        const done=events('conversation.item.input_audio_transcription.completed')[0];
        Object.assign(receipt,{transcript:done.transcript,item:done.item_id,clip_sha256:hash(bytes)});
      }
    } else {
      assert.equal(session.type,'translation');assert.equal(session.audio.output.language,'en');
      receipt.language='en';
      if (cfg.business) {
        const bytes=readFileSync(cfg.clip);assert.equal(hash(bytes),cfg.clip_sha256);
        for(let at=0; at<bytes.length; at+=9600)
          connection.send({type:'session.input_audio_buffer.append',audio:bytes.subarray(at,at+9600).toString('base64')});
        connection.send({type:'session.input_audio_buffer.append',audio:Buffer.alloc(48000).toString('base64')});
        const streamText=kind=>events(kind).map(e=>e.delta).join('');
        await wait(()=>events('session.output_audio.delta').length && meaning(streamText('session.output_transcript.delta')));
        const beforeFinish=types.length;
        await connection.finish({timeoutMs:75000});
        assert.equal(types.at(-1).type,'session.closed');
        const source=streamText('session.input_transcript.delta'), english=streamText('session.output_transcript.delta');
        assert.match(source,/交易/);assert.ok(meaning(english));
        const pcm=Buffer.concat(events('session.output_audio.delta').map(e=>{
          assert.equal(e.format,'pcm16');assert.equal(e.channels,1);assert.equal(e.sample_rate,24000);
          return Buffer.from(e.delta,'base64');
        }));
        const wav=wave(pcm);
        const owner=new OpenAI({baseURL:endpoint.href,apiKey:cfg.parent,maxRetries:0,timeout:90000});
        const asr=await owner.audio.transcriptions.create({file:await toFile(wav,'translation.wav',{type:'audio/wav'}),
          model:'qwen3-asr-0.6b',language:'en',response_format:'json'}).withResponse();
        assert.equal(asr.response.status,200);assert.ok(meaning(asr.data.text));
        Object.assign(receipt,{source,english,spoken:asr.data.text,pcm_bytes:pcm.length,wav_sha256:hash(wav),
          clip_sha256:hash(bytes),events_before_finish:beforeFinish,asr_trace:asr.response.headers.get('x-request-id')});
      } else {
        await connection.finish({timeoutMs:8000});
        assert.equal(types.at(-1).type,'session.closed');
      }
    }
    if (!isTranslation) connection.socket.close(1000);
    const limit=Date.now()+8000;
    while(closeCode===undefined && Date.now()<limit) await sleep(10);
    assert.equal(closeCode,1000);
    receipt.close_code=closeCode;
    receipt.events=types.map(e=>({type:e.type,id:e.event_id}));
    assert.ok(!error && receipt.events.every(e=>e.type && e.id));
    process.stdout.write(JSON.stringify(receipt)+'\n');
  } finally {
    if(connection.socket.readyState!==3) connection.socket.terminate();
  }
}
main().catch(error => {
  process.stderr.write('Credential redemption failed ('+error.name+')\n');
  process.exitCode=1;
});
