import type OpenAI from 'openai';
import {createSpeech, createTranscription, createTranslation} from '../client/client.mjs';

export async function run(client: OpenAI, file: File, signal: AbortSignal) {
  const clip = await createSpeech(client, {model:'voice', voice:'reader',
    input:'Hello', stream_format:'sse', response_format:'wav'}, {signal});
  const text = await createTranscription(client,{file,model:'asr',stream:true,response_format:'text'});
  const transcript = await createTranscription(client,{file,model:'asr'});
  const subtitle = await createTranslation(client,{file,model:'whisper-1',response_format:'vtt'});
  const a: Uint8Array = clip.audio;
  const b: string = text.text + transcript.text + subtitle.trim();
  // @ts-expect-error Usage is absent for a binary response.
  const count = clip.usage.total_tokens;
  return [a,b,count];
}
