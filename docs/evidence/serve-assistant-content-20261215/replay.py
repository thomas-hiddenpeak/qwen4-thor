"""Run captured frames through both readers and public SDK mock transports."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import augmented, events, HISTORY, image_controls, inputs, ROOT, SDKS

DIRECT = """
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
const {readAssistantMessages} = await import(pathToFileURL(process.argv[1]));
const results = {};
for (const [name, {frames, options}] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  try {
    const {thread_id: threadId, run_id: runId, assistant_id: assistantId, tool_outputs: toolOutputs} = options;
    const data = await readAssistantMessages(frames, {threadId, runId, assistantId, toolOutputs});
    results[name] = data.length;
  } catch (error) {
    if (!error.message.includes('Assistant')) throw error;
    results[name] = error.message;
  }
}
console.log(JSON.stringify(results));
"""


def pin(path):
    return sha256(path.read_bytes()).hexdigest()


def direct(plan, source):
    rows = augmented(SDKS[0])[1]
    reader = runpy.run_path(str(source / 'stream_client.py'))['read_assistant_messages']
    data, python = {}, {}
    for name, row in rows.items():
        frames = list(events(row['sse']))
        data[name] = dict(frames=frames, options=row['options'])
        try:
            python[name] = len(reader(frames, **row['options']))
        except ValueError as exc:
            python[name] = str(exc)
    node = subprocess.check_output([plan['node'], '--input-type=module', '-e', DIRECT,
                                    (source / 'stream_client.mjs').resolve()],
                                   input=json.dumps(data).encode(), timeout=30)
    return dict(python=python, node=json.loads(node), readers={
        'stream_client.' + ext: pin(source / ('stream_client.' + ext)) for ext in ('py', 'mjs')})


def capture(plan, sdk):
    matrix, changes = augmented(sdk)
    path = Path(plan['sdks'][sdk])
    cmd = ([path, '-IBWignore', HISTORY / 'replay.py'] if sdk.startswith('python') else
           [plan['node'], HISTORY / 'replay.mjs', path])
    sdk_errors = {}
    if sdk.startswith('python'):
        prior = {k: changes.pop(k) for k in ('missing_terminal_part', 'out_of_position')}
        sdk_errors = json.loads(subprocess.check_output(
            [path, '-IBWignore', HERE / 'sdk_shapes.py'], input=json.dumps(prior).encode(), timeout=30))
    rows = matrix | changes | image_controls(sdk)
    raw = subprocess.check_output(cmd, input=json.dumps(rows).encode(), timeout=90)
    return dict(inputs=inputs(sdk), result=json.loads(raw), sdk_errors=sdk_errors)


if __name__ == '__main__':
    setup = json.loads(Path(sys.argv[1]).read_bytes())
    records = dict(source=direct(setup, ROOT / 'tools/serve_responses'))
    if sys.argv[2] == 'before':
        reg = HERE.parent / 'serve-reader-provider-release-20261215/registration/packages.json'
        for role, package in json.loads(reg.read_bytes()).items():
            folder = Path(package['package'])
            assert pin(folder / 'manifest.json') == package['manifest_sha256']
            records[role] = direct(setup, folder / 'engine/clients/tools/serve_responses')
    else:
        with ThreadPoolExecutor(max_workers=3) as pool:
            records['sdks'] = dict(zip(SDKS, pool.map(lambda sdk: capture(setup, sdk), SDKS)))
    with Path(sys.argv[3]).open('x') as output:
        json.dump(records, output, indent=2)
        output.write('\n')
