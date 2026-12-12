"""Replay the original compaction SSE and malformed decoded frames through all three readers."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_audit.response_event_matrix import frames, verify_stream
from tools.serve_responses.stream_client import (
    ResponseStreamProtocolError, read_response_terminal, read_response_terminal_async)

WIRE = HERE.parent / 'serve-compaction-business-20261109/automatic.wire'
NODE_READER = ROOT / 'tools/serve_responses/stream_client.mjs'
VARIANTS = {'missing': {}, 'null_tag': {'type': None}, 'empty': {'type': ''},
            'numeric': {'type': 7}, 'array': {'type': []}, 'null_event': None,
            'future': {'type': 'response.future_event'}}


async def python_results(events):
    output = {'python_sync': {}, 'python_async': {}}
    for case, stream in [('original', events),
                         *((k, [events[0], v, *events[2:]]) for k, v in VARIANTS.items())]:
        async def iterator():
            for item in stream:
                yield item

        for name in output:
            try:
                terminal = (await read_response_terminal_async(iterator()) if name == 'python_async'
                            else read_response_terminal(stream))
                assert terminal is events[-1]['response']
                result = 'terminal'
            except ResponseStreamProtocolError as error:
                assert error.response_id == events[0]['response']['id']
                result = 'protocol_error'
            except TypeError:
                result = 'type_error'
            output[name][case] = result
    return output


def capture():
    raw = WIRE.read_bytes()
    events = frames(raw)
    response_id = verify_stream(events)
    results = asyncio.run(python_results(events))
    node = """
import { readFileSync } from 'node:fs';
const { readResponseTerminal, ResponseStreamProtocolError } = await import(process.argv[1]);
const { events, variants } = JSON.parse(readFileSync(0, 'utf8'));
const results = {};
for (const [name, stream] of [['original', events], ...Object.entries(variants).map(
  ([name, value]) => [name, [events[0], value, ...events.slice(2)]])]) {
  try {
    const terminal = await readResponseTerminal(stream);
    if (terminal !== events.at(-1).response) throw new Error('different terminal');
    results[name] = 'terminal';
  } catch (error) {
    if (error instanceof ResponseStreamProtocolError && error.response_id === events[0].response.id)
      results[name] = 'protocol_error';
    else if (error instanceof TypeError) results[name] = 'type_error';
    else throw error;
  }
}
console.log(JSON.stringify(results));
"""
    result = subprocess.run(['node', '--input-type=module', '-e', node, NODE_READER.as_uri()],
                            input=json.dumps(dict(events=events, variants=VARIANTS)), text=True,
                            capture_output=True, timeout=30, check=True)
    results['node'] = json.loads(result.stdout)
    return dict(source_sha256=hashlib.sha256(raw).hexdigest(), frames=len(events),
                response_id=response_id, readers=results)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', type=Path)
    args = parser.parse_args()
    current = capture()
    if args.capture:
        args.capture.write_text(json.dumps(current, indent=2) + '\n')
    else:
        previous = json.loads((HERE / 'before.json').read_bytes())
        assert current == json.loads((HERE / 'after.json').read_bytes())
        for key in ('source_sha256', 'frames', 'response_id'):
            assert current[key] == previous[key]
        assert current['frames'] == 111
        for name, rows in current['readers'].items():
            assert set(rows) == set(VARIANTS) | {'original'}
            for case, result in rows.items():
                assert result == ('terminal' if case in ('original', 'future') else 'protocol_error')
            old = previous['readers'][name]
            assert old['original'] == old['future'] == 'terminal'
            assert sum(old[k] == 'terminal' for k in VARIANTS if k != 'future') == 5
            assert old['null_event' if name == 'node' else 'array'] == 'type_error'
        print('Original 111-frame stream, unknown extension and six malformed frames verified on three readers.')
