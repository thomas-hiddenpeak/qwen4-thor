"""Compile the same consumer against two official SDKs and run it on the retained shell stream."""
import argparse
import gzip
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
sys.path.insert(0, str(PROJECT))
from tools.serve_audit.replay_response_events import replay_endpoint
from tools.serve_audit.response_event_matrix import frames
from tools.serve_audit.sdk_error_evidence import digest
from tools.serve_audit.speech_pressure_matrix import require

READER = Path('tools/serve_responses/stream_client.d.mts')
VERSION = 'Version 5.9.3'
TAGS = tuple('response.shell_call_command.' + s for s in ('added', 'delta', 'done'))
CONTROL = '''
type Added = Extract<ClientEvent, { type: 'response.shell_call_command.added' }>;
type Delta = Extract<ClientEvent, { type: 'response.shell_call_command.delta' }>;
type Done = Extract<ClientEvent, { type: 'response.shell_call_command.done' }>;
type Assert<T extends true> = T;
type RequiredCommand = Assert<Added['command'] extends string ? true : false>;
type RequiredIndex = Assert<Done['command_index'] extends number ? true : false>;
// @ts-expect-error Delta events carry a fragment.
type WrongCommand = Delta['command'];
// @ts-expect-error The position and sequence are required on every delta.
const missingPosition: Delta = { type: 'response.shell_call_command.delta', delta: 'x' };
// @ts-expect-error A command index is numeric.
const wrongIndex: Done['command_index'] = '0';
'''


def check(plan, tsc, wire):
    node = plan['node']
    compiler = [node, str(tsc.resolve())]
    require(subprocess.check_output([*compiler, '--version'], text=True).strip() == VERSION,
            'Unexpected TypeScript compiler')
    events = frames(wire)
    expected = [[e['type'], e['sequence_number'], e['output_index'], e['command_index'],
                 e.get('command', e.get('delta'))] for e in events if e['type'] in TAGS]
    require({r[0] for r in expected} == set(TAGS), 'Missing recorded command variants')
    result = {}
    build = PROJECT / 'build'
    build.mkdir(exist_ok=True)
    with replay_endpoint({'shell_full': ('wire', wire, events)}) as (base, counts):
        for sdk in ('node-6.34.0', 'node-7.47.0'):
            package = Path(plan['sdks'][sdk])
            require('node-' + json.loads((package / 'package.json').read_bytes())['version'] == sdk,
                    'Wrong SDK package')
            with tempfile.TemporaryDirectory(dir=build, prefix='shell-types-') as tmp:
                root = Path(tmp)
                module = root / 'node_modules/openai'
                module.parent.mkdir()
                module.symlink_to(package.resolve(), target_is_directory=True)
                reader = root / READER
                reader.parent.mkdir(parents=True)
                shutil.copyfile(PROJECT / READER, reader)
                sample = root / HERE.relative_to(PROJECT) / 'commands.mts'
                sample.parent.mkdir(parents=True)
                sample.write_bytes((HERE / sample.name).read_bytes())
                flags = [*compiler, '--pretty', 'false', '--strict', '--target', 'ES2022',
                         '--module', 'NodeNext', '--moduleResolution', 'NodeNext',
                         '--rootDir', str(root), '--outDir', str(root / 'compiled')]
                stock = sample.with_name('stock.mts')
                source = sample.read_text()
                stock.write_text(source.replace('type ClientEvent = ResponseStreamEventWithShellCommands<ResponseStreamEvent>;',
                                               'type ClientEvent = ResponseStreamEvent;'))
                original = subprocess.run([*flags, '--noEmit', stock], capture_output=True, text=True, timeout=45)
                errors = original.stdout + original.stderr
                if sdk == 'node-6.34.0':
                    require(original.returncode != 0 and
                            all(any('TS2678:' in line and tag in line for line in errors.splitlines())
                                for tag in TAGS), 'Expected the three absent stock discriminants: ' + errors[:900])
                else:
                    require(original.returncode == 0, 'Modern stock declarations failed: ' + errors[:900])
                controls = sample.with_name('controls.mts')
                with_native = ('\ndeclare const current: ClientEvent;\nconst same: ResponseStreamEvent = current;\n'
                               if sdk == 'node-7.47.0' else '')
                controls.write_text(source + CONTROL + with_native)
                run = subprocess.run([*flags, sample, controls], capture_output=True, text=True, timeout=45)
                require(run.returncode == 0, 'Consumer failed strict compilation: ' + (run.stdout + run.stderr)[:1400])
                compiled = (root / 'compiled' / sample.relative_to(root)).with_suffix('.mjs')
                script = ("import OpenAI from 'openai'; import { observe } from " + json.dumps(compiled.as_uri()) +
                          "; const api = new OpenAI({baseURL: process.argv[1], apiKey: 'local-replay', maxRetries: 0});"
                          " console.log(JSON.stringify(await observe(api)));")
                rows = json.loads(subprocess.check_output([node, '--input-type=module', '-e', script, base],
                                                          cwd=root, timeout=30))
                require(rows == expected, 'Compiled consumer changed a native command or its position')
                result[sdk] = dict(stock_missing=list(TAGS) if original.returncode else [], strict_pass=True,
                                   sdk_types_sha256=digest((package / 'resources/responses/responses.d.mts').read_bytes()),
                                   command_events=rows)
        require(dict(counts) == {'shell_full': 2}, 'Each compiled consumer must issue one request')
    return dict(compiler=VERSION, compiler_sha256=digest((tsc.resolve().parent.parent / 'lib/_tsc.js').read_bytes()),
                consumer_sha256=digest((HERE / 'commands.mts').read_bytes()),
                reader_sha256=digest((PROJECT / READER).read_bytes()), http_requests=2, sdks=result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk-plan', type=Path, required=True)
    parser.add_argument('--tsc', type=Path, required=True)
    parser.add_argument('--http', type=Path, default=HERE / 'http.json.gz')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    wire = json.loads(gzip.decompress(args.http.read_bytes()))['shell_full'].encode()
    observed = check(json.loads(args.sdk_plan.read_bytes()), args.tsc, wire)
    args.output.write_text(json.dumps(observed, indent=2) + '\n')
