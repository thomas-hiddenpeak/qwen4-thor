import assert from 'node:assert/strict';
import test from 'node:test';
import {combineChunks, readCompletion} from './client.mjs';

const base = {model:'alias'};
const usage = {prompt_tokens:2, completion_tokens:2, total_tokens:4};
const chunk = (...indices) => ({...base, id:'cmpl-test', created:1, object:'text_completion',
  choices:indices.map(index => ({index, text:'中 data: [DONE]', finish_reason:'stop', logprobs:null}))});
const frames = rows => rows.map(row => 'data: '+JSON.stringify(row)+'\r\n\r\n').join('')+'data: [DONE]\n\n';
const response = data => Response.json({...data, usage});

test('prompt cardinality with nullable flags, flat token IDs, and best_of selection', async () => {
  for (const prompt of [null, 'x', [], [3,7], ['x'], [[]]]) {
    const input = Response.json({...chunk(0), usage: !prompt?.length || Array.isArray(prompt[0]) ?
      {...usage, prompt_tokens:1, total_tokens:3} : usage});
    const result = await readCompletion(input, {...base, prompt, n:null, stream:null});
    assert.deepEqual(result.choices, chunk(0).choices);
  }
  for (const prompt of [['', 'b'], [[], [5]]]) {
    const request = {...base, prompt, n:2, best_of:3};
    const result = await readCompletion(response(chunk(0,1,2,3)), request);
    assert.equal(result.choices.length, 4);
    for (const data of [chunk(0,1), chunk(0,1,3,2), chunk(0,1,2,3,4,5)]) {
      await assert.rejects(readCompletion(response(data), request));
    }
  }
});

test('bind cancellation identity, budget and prompt groups before accepting a reply', async () => {
  const request = {...base, request_id:'cmpl-test', cancel_token:'0'.repeat(64),
    prompt:['甲','乙'], n:2, echo:true, max_tokens:0};
  const data = {...chunk(0,1,2,3), usage:{...usage, completion_tokens:0, total_tokens:2}};
  for (const row of data.choices) row.text = request.prompt[Math.floor(row.index / 2)];
  assert.deepEqual(await readCompletion(Response.json(data), request), data);
  for (const bad of [{...data, id:'other'}, {...data, usage}]) {
    await assert.rejects(readCompletion(Response.json(bad), request));
  }
  data.choices[2].text = '甲';
  await assert.rejects(readCompletion(Response.json(data), request));
  await assert.rejects(readCompletion(response(chunk(0)), {...base, prompt:[3]}));
});

test('only a complete data event can end a stream', () => {
  const request = {...base, stream:true, prompt:['a','b']};
  const rows = [chunk(1),chunk(0)], source = frames(rows);
  assert.deepEqual(combineChunks(rows, ': comment\r\n\r\n'+source, request), chunk(0,1));
  for (const bad of [source.trimEnd(), source+'data: x', source+'data: [DONE]\n\n']) {
    assert.throws(() => combineChunks(rows, bad, request));
  }
  for (const bad of [[chunk(1)], [...rows,chunk(0)], [...rows,{...chunk(),usage}]]) {
    assert.throws(() => combineChunks(bad, frames(bad), request));
  }
});

test('one aggregate usage when requested', () => {
  const request = {...base, stream:true, stream_options:{include_usage:true}};
  const body = {...chunk(0),usage:null}, end = {...chunk(),usage}, rows = [body,end];
  assert.deepEqual(combineChunks(rows, frames(rows), request), {...chunk(0),usage});
  for (const bad of [[body],[body,end,end],[body,{...end,id:'cmpl-2'}],[chunk(0),end],
    [body,{...end,usage:{...usage,total_tokens:2}}]]) {
    assert.throws(() => combineChunks(bad, frames(bad), request));
  }
});

test('original JSON numbers and escaped field names', async () => {
  const raw = JSON.stringify({...chunk(0),usage});
  for (const value of ['true','1e-400','false','"0"','0,"in\\u0064ex":0']) {
    const result = new Response(raw.replace('"index":0','"index":'+value),
      {headers:{'content-type':'application/json'}});
    await assert.rejects(readCompletion(result,base));
  }
});

test('invalid plans do not describe successful results', async () => {
  for (const invalid of [{prompt:[1,'a']}, {prompt:[true]}, {n:true}, {n:129}, {n:3,best_of:2},
    {best_of:2,stream:true}, {stream:0}, {stream:true,stream_options:{include_usage:null}}]) {
    await assert.rejects(readCompletion(response(chunk(0)),{...base,...invalid}));
  }
});
