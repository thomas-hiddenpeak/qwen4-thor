import type OpenAI from 'openai';
import type { ResponseStreamEvent } from 'openai/resources/responses/responses.mjs';
import type { ResponseStreamEventWithShellCommands } from '../../../tools/serve_responses/stream_client.mjs';

type ClientEvent = ResponseStreamEventWithShellCommands<ResponseStreamEvent>;

async function commands(events: AsyncIterable<ClientEvent>) {
  const rows: [string, number, number, number, string][] = [];
  for await (const event of events) {
    switch (event.type) {
      case 'response.shell_call_command.added':
      case 'response.shell_call_command.done':
        rows.push([event.type, event.sequence_number, event.output_index, event.command_index, event.command]);
        break;
      case 'response.shell_call_command.delta':
        rows.push([event.type, event.sequence_number, event.output_index, event.command_index, event.delta]);
        break;
    }
  }
  return rows;
}

// The caller supplies a client connected to the retained native HTTP replay.
export async function observe(client: OpenAI) {
  return commands(await client.responses.create({ model: 'thor-replay', input: 'shell_full', stream: true }));
}
