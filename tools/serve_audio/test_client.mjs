import test from 'node:test';
import assert from 'node:assert/strict';
import {readAudio} from './client.mjs';

const model = {model:'alias',file:'fixture'};
const usage = {type:'tokens',input_tokens:2,output_tokens:1,total_tokens:3,
  input_token_details:{audio_tokens:1,text_tokens:1}};
const raw = (v,media,length=Buffer.byteLength(v)) => new Response(v,
  {headers:{'content-type':media,'content-length':String(length)}});
const asr = (v,opts={}) => readAudio(Response.json(v),'transcriptions',{...model,...opts});

test('silent text and subtitle responses still have a complete body', async () => {
  for (const [response_format,media,value] of [['text','text/plain',''],['srt','application/x-subrip',''],
    ['vtt','text/vtt','WEBVTT\n\n']]) {
    const request = {...model,response_format};
    assert.equal(await readAudio(raw(value,media),'transcriptions',request),value);
    await assert.rejects(readAudio(raw(value,media,1),'transcriptions',request));
  }
  await assert.rejects(readAudio(raw('','application/json'),'transcriptions',model));
});

test('streamed silence requires a completion event', async () => {
  const value = {type:'transcript.text.done',text:'',usage};
  const source = 'event: transcript.text.done\ndata: '+JSON.stringify(value)+'\n\n';
  const read = bytes => readAudio(raw(bytes,'text/event-stream'),'transcriptions',
    {...model,stream:true,response_format:'text'});
  assert.deepEqual(await read(source),value);
  for (const bad of [source.slice(0,-1),source+source,': keep-alive\n\n','data: [DONE]\n\n']) {
    await assert.rejects(read(bad));
  }
});

test('word and segment intervals belong to the recorded duration', async () => {
  const options = {response_format:'verbose_json',timestamp_granularities:['segment','word']};
  const value = {text:'a',language:'english',duration:1,usage:{type:'duration',seconds:1},
    words:[{word:'a', start:0.1,end:0.8}],segments:[{id:0,start:0,end:1,text:'a'}]};
  assert.deepEqual(await asr(value,options),value);
  for (const bad of [{segments:null},{segments:[]},{text:'b'},{words:[...value.words,...value.words]},
    {words:[{word:'a',start:1,end:2}]},{usage:{type:'duration',seconds:true}}]) {
    await assert.rejects(asr({...value,...bad},options));
  }
});

test('transcription token probabilities and exact usage', async () => {
  const row = {token:'a',logprob:-0.5,bytes:[97]}, value = {text:'a',logprobs:[row],usage};
  const opts = {include:['logprobs']};
  assert.deepEqual(await asr(value,opts),value);
  await assert.rejects(asr({...value,logprobs:[]},opts));
  const badBytes = JSON.stringify(value).replace('[97]','[97.0000000000000001]');
  await assert.rejects(readAudio(raw(badBytes,'application/json'),'transcriptions',{...model,...opts}));
  for (const bad of [{bytes:[true]}, {logprob:0.1}, {bytes:[256]}]) {
    await assert.rejects(asr({...value,logprobs:[{...row,...bad}]},opts));
  }
  const number = JSON.stringify(value).replace('"input_tokens":2','"input_tokens":2.0000000000000001');
  await assert.rejects(readAudio(raw(number,'application/json'),'transcriptions',model));
});

test('verbose English translations cannot be substituted for plain JSON', async () => {
  const value = {text:'test',language:'english',duration:1.2};
  const body = {...model,response_format:'verbose_json'};
  assert.deepEqual(await readAudio(Response.json(value),'translations',body),value);
  await assert.rejects(readAudio(Response.json(value),'translations',model));
  await assert.rejects(readAudio(Response.json({...value,language:'other'}),'translations',body));
});

test('subtitle order, interval and final delimiter', async () => {
  const read = value => readAudio(raw(value,'application/x-subrip'),'translations',
    {...model,response_format:'srt'});
  const cue = '1\n00:00:01,500 --> 00:00:03,000\nTest\n\n';
  assert.equal(await read(cue),cue);
  for (const bad of [cue.slice(0,-1),'2'+cue.slice(1),cue.replace('03,000','01,000'),
    cue+'2'+cue.slice(1),cue.replace('00:03,000','10:00,001')]) {
    await assert.rejects(read(bad));
  }
});
