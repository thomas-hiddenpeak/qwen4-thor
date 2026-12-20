// Complete q4t Speech and ASR replies, including named SSE terminal events.
import {isDeepStrictEqual} from 'node:util';
import {exactInteger, parseResponseObject, responseBytes, singleWriteClient}
  from '../serve_responses/write_client.mjs';

const speech = {wav:'audio/wav', pcm:'audio/pcm', mp3:'audio/mpeg', aac:'audio/aac',
  opus:'audio/ogg', flac:'audio/flac'};
const plain = {text:'text/plain', srt:'application/x-subrip', vtt:'text/vtt'};
const sse = 'text/event-stream';
const count = v => Number.isSafeInteger(v) && v >= 0;
const seconds = v => Number.isFinite(v) && v >= 0 && v <= 600;
const text = v => typeof v === 'string' && !/[\uD800-\uDFFF]/u.test(v);
const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
const decode = data => new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(data);

function check(ok, message = 'Inconsistent audio result') {
  if (!ok) throw new TypeError(message);
}

function json(source) {
  // Check array elements (including token bytes) as well as named counts.
  const obj = parseResponseObject(source, new Set(), (value, token) =>
    Number.isFinite(value) && (!Number.isInteger(value) || exactInteger(token)));
  check(!Object.hasOwn(obj,'error'), 'Audio error');
  return obj;
}

function usage(value, transcription = false) {
  check(object(value) && count(value.input_tokens) && count(value.output_tokens) &&
    count(value.total_tokens) && value.input_tokens + value.output_tokens === value.total_tokens,
    'Invalid audio token usage');
  if (transcription) {
    const p = value.input_token_details;
    check(value.type === 'tokens' && object(p) && count(p.audio_tokens) && count(p.text_tokens) &&
      p.audio_tokens + p.text_tokens === value.input_tokens, 'Invalid transcription input usage');
  } else check(value.input_tokens && value.output_tokens, 'Missing speech token usage');
  return value;
}

function* events(data, terminal) {
  const source = decode(data).replace(/\r\n?/g, '\n');
  check(source.endsWith('\n\n'), 'Incomplete audio event');
  let done = false;
  for (const record of source.slice(0,-2).split('\n\n')) {
    const fields = Object.create(null);
    for (const line of record.split('\n')) {
      if (!line || line.startsWith(':')) continue;
      const colon = line.indexOf(':'), name = line.slice(0, colon);
      check(colon > 0 && ['event','data'].includes(name) && !(name in fields), 'Invalid audio event');
      fields[name] = line.slice(colon+1).replace(/^ /, '');
    }
    if (!Object.keys(fields).length) continue;
    check(!done && fields.event && fields.data, 'Unexpected audio event');
    const row = json(fields.data);
    check(row.type === fields.event, 'Audio event mismatch');
    done = row.type === terminal;
    yield row;
  }
  check(done, 'Missing audio terminal');
}

function checkAudio(data, fmt) {
  check(data.length, 'Empty speech audio');
  if (fmt === 'wav') {
    check(data.length > 44 && !(data.length % 2) && data.toString('latin1',0,4) === 'RIFF' &&
      data.readUInt32LE(4) === data.length-8 && data.toString('latin1',8,16) === 'WAVEfmt ' &&
      data.readUInt32LE(16) === 16 && data.readUInt16LE(20) === 1 && data.readUInt16LE(22) === 1 &&
      data.readUInt32LE(24) === 24000 && data.readUInt32LE(28) === 48000 && data.readUInt16LE(32) === 2 &&
      data.readUInt16LE(34) === 16 && data.toString('latin1',36,40) === 'data' &&
      data.readUInt32LE(40) === data.length-44, 'Invalid q4t WAV');
  } else if (fmt === 'pcm') check(data.length % 2 === 0, 'Partial PCM sample');
  else if (fmt === 'opus') {
    let offset = 0, final = false;
    while (offset < data.length) {
      check(!final && offset+27 <= data.length && data.toString('latin1',offset,offset+5) === 'OggS\0');
      final = Boolean(data[offset+5] & 4);
      const start = offset+27, end = start+data[offset+26];
      check(end <= data.length && (offset || data.toString('latin1',end,end+8) === 'OpusHead'));
      offset = end + data.subarray(start,end).reduce((a,b) => a+b,0);
    }
    check(final && offset === data.length, 'Incomplete Ogg stream');
  } else if (fmt === 'flac') {
    check(data.length >= 42 && data.toString('latin1',0,4) === 'fLaC' && (data[4] & 127) === 0 &&
      data.readUIntBE(5,3) === 34, 'Invalid FLAC stream info');
    let offset = 4;
    for (;;) {
      check(offset+4 <= data.length);
      const last = data[offset] & 128;
      offset += 4 + data.readUIntBE(offset+1,3);
      if (last) break;
    }
    check(offset+6 < data.length && data[offset] === 255 && (data[offset+1] & 254) === 248);
  } else {
    // Raw 24 kHz MPEG-2 Layer III or ADTS from q4t's native encoder.
    const rates = [0,8,16,24,32,40,48,56,64,80,96,112,128,144,160,0];
    let offset = 0;
    while (offset < data.length) {
      check(offset+7 <= data.length && data[offset] === 255);
      const [a,b,c,d,e] = data.subarray(offset+1,offset+6);
      let size;
      if (fmt === 'aac') {
        check((a & 0xf6) === 0xf0 && (b & 60) === 24);
        size = ((c & 3) << 11) | (d << 3) | (e >> 5);
      } else {
        check((a & 254) === 242 && (b & 12) === 4);
        size = rates[b >> 4]*3 + ((b >> 1) & 1);
      }
      check(size > 7 && offset+size <= data.length, 'Incomplete speech frame');
      offset += size;
    }
  }
}

function speechResult(data, fmt, stream) {
  let tokens = null;
  if (stream) {
    const chunks = [];
    for (const row of events(data,'speech.audio.done')) {
      if (row.type === 'speech.audio.done') {
        tokens = usage(row.usage);
        continue;
      }
      check(row.type === 'speech.audio.delta' && text(row.audio) && row.audio.length &&
        row.audio.length <= 87384, 'Invalid speech event');
      const bytes = Buffer.from(row.audio,'base64');
      check(bytes.length <= 65536 && bytes.toString('base64') === row.audio, 'Invalid speech encoding');
      chunks.push(bytes);
    }
    data = Buffer.concat(chunks);
  }
  checkAudio(data, fmt);
  return {audio:data, usage:tokens};
}

function subtitles(source, fmt) {
  if (fmt === 'vtt') {
    check(source.startsWith('WEBVTT\n\n'), 'Missing WebVTT header');
    source = source.slice(8);
  }
  if (!source) return;  // Silence.
  const stamp = '[0-9]{2}:[0-5][0-9]:[0-5][0-9]' + (fmt === 'vtt' ? '\\.' : ',') + '[0-9]{3}';
  const times = new RegExp('^' + stamp + ' --> ' + stamp + '$');
  check(source.endsWith('\n\n'), 'Incomplete subtitle');
  const limit = fmt === 'vtt' ? '00:10:00.000' : '00:10:00,000';
  let previous = '';
  for (const [index,cue] of source.slice(0,-2).split('\n\n').entries()) {
    const lines = cue.split('\n');
    check(lines.length === 3 && lines[0] === String(index+1) && lines[2] &&
      times.test(lines[1]), 'Invalid subtitle cue');
    const [start,end] = lines[1].split(' --> ');
    check(previous <= start && start < end && end <= limit, 'Invalid subtitle timing');
    previous = end;
  }
}

function segments(result, diarized) {
  check(seconds(result.duration) && Array.isArray(result.segments));
  let previous = 0;
  for (const [i,row] of result.segments.entries()) {
    check(object(row) && seconds(row.start) && seconds(row.end) &&
      row.start <= row.end && row.end <= result.duration && text(row.text));
    if (diarized) check(row.type === 'transcript.text.segment' && row.id === String(i) &&
      text(row.speaker) && row.speaker);
    else {
      check(row.id === i && row.text && previous <= row.start);
      previous = row.end;
    }
  }
  if (!diarized) check(result.segments.map(row=>row.text).join(' ') === result.text,
    'Segment text mismatch');
}

function probabilities(rows) {
  check(Array.isArray(rows) && rows.every(row => object(row) && text(row.token) &&
    Number.isFinite(row.logprob) && row.logprob <= 0 && Array.isArray(row.bytes) &&
    row.bytes.length && row.bytes.every(b => count(b) && b < 256)), 'Invalid ASR probability');
  return rows;
}

function transcript(data, request, translation, fmt, stream) {
  const diarized = fmt === 'diarized_json', logprobs = request.include?.includes('logprobs');
  let result;
  if (stream) {
    const deltas = [], parts = [], scores = [];
    for (const row of events(data,'transcript.text.done')) {
      if (row.type === 'transcript.text.delta') {
        check(text(row.delta) && row.delta);
        if (diarized) check(deltas.length === parts.length && row.segment_id === String(parts.length));
        deltas.push(row.delta);
        if (logprobs) {
          for (const value of probabilities(row.logprobs)) scores.push(value);
        }
      } else if (row.type === 'transcript.text.segment') {
        check(diarized && deltas.length === parts.length+1 && text(row.text) &&
          [row.text,' '+row.text].includes(deltas.at(-1)));
        parts.push(row);
      } else {
        check(row.type === 'transcript.text.done', 'Unexpected transcript event');
        result = row;
      }
    }
    check(deltas.join('') === result.text, 'Transcript deltas disagree');
    if (diarized) check(parts.length === deltas.length && isDeepStrictEqual(parts,result.segments),
      'Speaker segments disagree');
    if (logprobs) check(isDeepStrictEqual(scores,result.logprobs));
  } else if (Object.hasOwn(plain,fmt)) {
    const source = decode(data);
    if (fmt !== 'text') subtitles(source,fmt);
    return source;
  } else {
    result = json(decode(data));
    check(!Object.hasOwn(result,'type'));
  }
  check(text(result.text), 'Invalid transcript');
  if (translation) {
    if (fmt === 'verbose_json') check(result.language === 'english' && seconds(result.duration));
    else check(Object.keys(result).length === 1, 'Unexpected translation format');
  } else if (fmt === 'verbose_json') {
    check(text(result.language) && seconds(result.duration));
    check(result.usage?.type === 'duration' && result.usage.seconds === result.duration);
    const stamps = request.timestamp_granularities?.length ? request.timestamp_granularities : ['segment'];
    if (stamps.includes('segment')) segments(result,false);
    if (stamps.includes('word')) {
      check(Array.isArray(result.words));
      let previous = 0;
      for (const row of result.words) {
        check(object(row) && text(row.word) && row.word && seconds(row.start) && seconds(row.end) &&
          previous <= row.start && row.start <= row.end && row.end <= result.duration);
        previous = row.end;
      }
    }
  } else {
    usage(result.usage,true);
    if (diarized) {
      check(result.task === 'transcribe');
      segments(result,true);
      let offset = 0;
      for (const row of result.segments) {
        if (offset && !result.text.startsWith(row.text,offset)) {
          check(result.text[offset] === ' ');
          ++offset;
        }
        check(result.text.startsWith(row.text,offset));
        offset += row.text.length;
      }
      check(offset === result.text.length, 'Speaker text mismatch');
    }
    if (logprobs) check(Boolean(probabilities(result.logprobs).length) === Boolean(result.text),
      'Transcript probability coverage mismatch');
  }
  return result;
}

function plan(route, request) {
  check(['speech','transcriptions','translations'].includes(route) && object(request) &&
    text(request.model) && request.model, 'Expected an audio request body');
  const create = route === 'speech', translate = route === 'translations';
  const fmt = request.response_format ?? (create ? 'mp3' : 'json');
  check(text(fmt));
  if (create) {
    const mode = request.stream_format ?? 'audio';
    check(['audio','sse'].includes(mode) && Object.hasOwn(speech,fmt));
    return {fmt,stream:mode === 'sse',media:mode === 'sse' ? sse : speech[fmt]};
  }
  const stream = request.stream ?? false;
  check(request.file != null && typeof stream === 'boolean' && (!translate || !stream) &&
    (Object.hasOwn(plain,fmt) || ['json','verbose_json','diarized_json'].includes(fmt)) &&
    (!translate || fmt !== 'diarized_json') && (!stream || ['json','text','diarized_json'].includes(fmt)));
  return {fmt,stream,media:stream ? sse : plain[fmt] ?? 'application/json'};
}

export async function readAudio(wire, route, body, captured) {
  const {fmt, stream, media} = plan(route,body);
  const bytes = await responseBytes(wire,media,captured,!stream && ['text','srt'].includes(fmt));
  const data = Buffer.from(bytes);
  return route === 'speech' ? speechResult(data,fmt,stream) :
    transcript(data,body,route === 'translations',fmt,stream);
}

async function create(client, route, request, {signal} = {}) {
  const {file, ...fields} = request;
  const body = structuredClone(fields);
  if (file !== undefined) body.file = file;  // The SDK owns the multipart encoding.
  const {media} = plan(route,body);
  const wire = await singleWriteClient(client).audio[route].create(body,
    {signal, headers:{Accept:media}}).asResponse();
  return readAudio(wire,route,body);
}

export const createSpeech = (client,request,options) => create(client,'speech',request,options);
export const createTranscription = (client,request,options) => create(client,'transcriptions',request,options);
export const createTranslation = (client,request,options) => create(client,'translations',request,options);
