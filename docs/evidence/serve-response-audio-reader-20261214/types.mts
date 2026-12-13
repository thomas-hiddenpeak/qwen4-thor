import type { Response, ResponseCreateParams, ResponseStreamEvent }
  from 'openai/resources/responses/responses';
import { readResponseResource, readResponseTerminal, ResponseStreamCursor }
  from '../../../tools/serve_responses/stream_client.mjs';

declare const resource: Response;
declare const request: ResponseCreateParams;
declare const events: AsyncIterable<ResponseStreamEvent>;
const retrieved = readResponseResource(resource, { request, responseId: resource.id });
const checkpoint = new ResponseStreamCursor(retrieved.id, 7, true);
const restored = new ResponseStreamCursor(checkpoint.response_id, checkpoint.sequence_number,
  checkpoint.saw_output);
const terminal = await readResponseTerminal(events, { cursor: restored,
  request, retrieveStored: async () => retrieved });
const history: Response[] = [terminal, retrieved];
const steps: number | undefined = terminal.q4t_moderation_usage?.model_steps;
const cost: number | undefined = retrieved.q4t_moderation_usage?.total_tokens;
void [history, steps, cost];
const pcm: 'pcm16' | undefined = retrieved.q4t_audio?.format;
const rate: 24000 | undefined = terminal.q4t_audio?.sample_rate_hz;
const channels: 1 | undefined = terminal.q4t_audio?.channels;
const transcript: string | undefined = terminal.q4t_audio?.transcript;
const digest: string | undefined = terminal.q4t_audio?.sha256;
const encoded: string | undefined = terminal.q4t_audio?.data;
void [pcm, rate, channels, transcript, digest, encoded];
