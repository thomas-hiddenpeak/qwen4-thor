import type OpenAI from 'openai';
import type { ResponseStreamEvent } from 'openai/resources/responses/responses.mjs';
import type {
  CompatibleResponseStreamEvent,
} from '../../../tools/serve_responses/stream_client.mjs';

type ClientEvent = CompatibleResponseStreamEvent<ResponseStreamEvent>;

async function read(events: AsyncIterable<ClientEvent>) {
  const progress: { item_id: string; output_index: number; sequence_number: number }[] = [];
  let frames = 0;
  let terminal: string | undefined;
  for await (const event of events) {
    frames++;
    switch (event.type) {
      case 'response.compaction.compacting':
        progress.push({ item_id: event.item_id, output_index: event.output_index,
                        sequence_number: event.sequence_number });
        break;
      case 'response.completed':
        terminal = event.response.id;
        break;
    }
  }
  return { frames, progress, terminal };
}

export async function observe(client: OpenAI) {
  return read(await client.responses.create({ model: 'thor-replay', input: 'compaction', stream: true }));
}
