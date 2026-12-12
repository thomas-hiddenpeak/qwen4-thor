import type {AssistantStream} from 'openai/lib/AssistantStream';
import type {Message} from 'openai/resources/beta/threads/messages';
import {readAssistantMessages} from './stream_client.mjs';

declare const stream: AssistantStream;
const messages = await readAssistantMessages(stream);
for (const message of messages) {
  const original: Message = message;
  const id: string = message.id;
  const status: Message['status'] = message.status;
  // @ts-expect-error A Run message has no step index.
  const index = message.step_index;
}
