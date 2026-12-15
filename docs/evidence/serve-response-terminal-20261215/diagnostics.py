"""Check the original budget-limited diagnostic with both native stream readers."""
import asyncio
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REPLAY = runpy.run_path(str(HERE / 'replay.py'))
sys.path.insert(0, str(HERE.parents[2]))
from tools.serve_responses import stream_client as reader


async def check():
    request, _, events = REPLAY['load'](REPLAY['TRACES']['tool'].with_name('incomplete'))
    last = events[-1]['response']
    assert last['status'] == 'incomplete' and last['output'][0]['status'] == 'incomplete'
    assert last['incomplete_details']['reason'] == 'max_output_tokens'
    assert events[4]['type'] == 'response.reasoning_text.delta'

    async def stream():
        for event in events:
            yield event
    cursor = reader.ResponseStreamCursor()
    result = await reader.read_response_terminal_async(stream(), request=request, cursor=cursor)
    assert result is last
    direct = reader.ResponseStreamCursor()
    assert reader.read_response_terminal(events, request=request, cursor=direct) is last
    script = """
      import {readResponseTerminal, ResponseStreamCursor} from './tools/serve_responses/stream_client.mjs';
      import {readFileSync} from 'node:fs';
      import assert from 'node:assert/strict';
      const {events,request} = JSON.parse(readFileSync(0,'utf8'));
      const cursor = new ResponseStreamCursor();
      const result = await readResponseTerminal(events, {request,cursor});
      assert.equal(result, events.at(-1).response);
      console.log(cursor.sequence_number);
    """
    node = subprocess.check_output(['node', '--input-type=module', '-e', script], timeout=12,
        cwd=HERE.parents[2], input=json.dumps(dict(request=request, events=events)).encode())
    assert int(node) == cursor.sequence_number == direct.sequence_number == len(events) - 1
    return dict(status=last['status'], reason=last['incomplete_details']['reason'], frames=len(events),
                python=direct.sequence_number, python_async=cursor.sequence_number, node=int(node))


if __name__ == '__main__':
    print(json.dumps(asyncio.run(check()), indent=2))
