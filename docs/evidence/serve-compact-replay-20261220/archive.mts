import type {CompactArchive, CompactWindow, CompactWindowItem} from './stream_client.mjs';
import {inspectCompactArchive} from './stream_client.mjs';

export async function archive(response: Response): Promise<CompactArchive> {
  return inspectCompactArchive(response);
}

export function checkTypes(saved: CompactArchive, current: CompactWindow) {
  // @ts-expect-error an archived window does not authorize resubmission
  current = saved;
  // @ts-expect-error callers must not extend archived arrays
  saved.output.push(current.output[0]);
  for (const item of saved.output) {
    if (item.type === 'custom_tool_call' || item.type === 'custom_tool_call_output') {
      item.status?.toLowerCase();
      // @ts-expect-error archived custom item state is not a public input
      const publicItem: CompactWindowItem = item;
    }
  }
  for (const item of current.output) {
    if (item.type === 'custom_tool_call' || item.type === 'custom_tool_call_output') {
      const absent: undefined = item.status;
      // @ts-expect-error public custom items cannot carry status
      item.status = 'completed';
    }
  }
}
