"""Check a strictly typed compaction consumer against the original Thor SSE."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_audit.replay_response_events import replay_endpoint
from tools.serve_audit.response_event_matrix import frames, verify_stream
from tools.serve_audit.speech_pressure_matrix import require

READER = Path('tools/serve_responses/stream_client.d.mts')
TAG = 'response.compaction.compacting'
TYPES = 'resources/responses/responses.d.mts'
VERSIONS = ('node-6.34.0', 'node-7.47.0')
PREVIOUS = HERE.parent / 'serve-stored-tool-wire-20261212/typescript.json'
CONTROLS = """
type Progress = Extract<ClientEvent, { type: 'response.compaction.compacting' }>;
declare const progress: Progress;
const id: string = progress.item_id;
const position: number = progress.output_index;
const sequence: number = progress.sequence_number;
// @ts-expect-error Progress contains an item ID and two positions.
const fragment = progress.delta;
// @ts-expect-error Every compaction event identifies an output item.
const incomplete: Progress = { type: 'response.compaction.compacting', output_index: 0, sequence_number: 0 };
"""


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def observed_tags():
    with (PREVIOUS.parent / 'matrix.csv').open() as source:
        return sorted({r['event'] for r in csv.DictReader(source) if r['wire_cases']})


def wire():
    catalog = json.loads((HERE.parent / 'serve-responses-event-coverage-20261209/sources.json').read_bytes())
    spec, = [case for case in catalog['captures'] if case['name'] == 'compaction']
    path = HERE.parent / spec['path']
    require(spec['format'] == 'wire' and sha(path) == spec['sse_sha256'] == spec['sha256'], 'Wrong SSE')
    body = path.read_bytes()
    events = frames(body)
    progress, = [event for event in events if event['type'] == TAG]
    observed = {key: progress[key] for key in ('item_id', 'output_index', 'sequence_number')}
    return body, events, dict(frames=len(events), progress=[observed], terminal=verify_stream(events))


def capture(plan, tsc):
    node = plan['node']
    body, events, expected = wire()
    previous = json.loads(PREVIOUS.read_bytes())
    require(subprocess.check_output([node, tsc, '--version'], text=True).strip() == previous['compiler']
            and sha(tsc.resolve().parents[1] / 'lib/_tsc.js') == previous['compiler_sha256'], 'Wrong compiler')
    result = dict(compiler=previous['compiler'], compiler_sha256=previous['compiler_sha256'],
                  reader_sha256=sha(ROOT / READER), wire_sha256=hashlib.sha256(body).hexdigest(), sdks={})
    tags = observed_tags()
    result['checked_discriminants'] = tags
    with replay_endpoint({'compaction': ('wire', body, events)}) as (url, counts):
        for sdk in VERSIONS:
            pkg = Path(plan['sdks'][sdk]).resolve()
            identity = json.loads((pkg / 'package.json').read_bytes())
            require(identity['name'] == 'openai' and sdk == 'node-' + identity['version'] and
                    sha(pkg / TYPES) == previous['sdks'][sdk]['sdk_types_sha256'], 'Wrong SDK')
            with tempfile.TemporaryDirectory(dir=ROOT / 'build') as tmp:
                root = Path(tmp)
                (root / 'node_modules').mkdir()
                (root / 'node_modules/openai').symlink_to(pkg, target_is_directory=True)
                reader = root / READER
                reader.parent.mkdir(parents=True)
                shutil.copyfile(ROOT / READER, reader)
                sample = root / HERE.relative_to(ROOT) / 'consumer.mts'
                sample.parent.mkdir(parents=True)
                source = (HERE / sample.name).read_text()
                flags = [node, tsc, '--pretty', 'false', '--strict', '--target', 'ES2022', '--module',
                         'NodeNext', '--moduleResolution', 'NodeNext', '--rootDir', root, '--outDir', root / 'out']
                sample.write_text(source.replace('CompatibleResponseStreamEvent', 'ResponseStreamEventWithShellCommands'))
                baseline = subprocess.run([*flags, '--noEmit', sample], capture_output=True, text=True, timeout=60)
                missing = baseline.returncode != 0
                require(missing == (sdk == 'node-6.34.0') and
                        (not missing or any('TS2678:' in row and TAG in row for row in baseline.stdout.splitlines())),
                        'Unexpected result using the previous reader: ' + baseline.stdout[:700])
                sample.write_text(source)
                controls = CONTROLS + '\ntype Captured = ' + ' | '.join(map(json.dumps, tags)) + ';\n'
                controls += "type Absent<T extends never> = T;\ntype Covered = Absent<Exclude<Captured, ClientEvent['type']>>;\n"
                if not missing:
                    controls += 'declare const current: ClientEvent;\nconst native: ResponseStreamEvent = current;\n'
                sample.with_name('controls.mts').write_text(source + controls)
                subprocess.run([*flags, sample, sample.with_name('controls.mts')], check=True, timeout=60)
                module = (root / 'out' / sample.relative_to(root)).with_suffix('.mjs').as_uri()
                script = ("import OpenAI from 'openai'; import { observe } from " + json.dumps(module) +
                          "; console.log(JSON.stringify(await observe(new OpenAI({baseURL: process.argv[1], "
                          "apiKey:'local-replay', maxRetries:0}))));")
                actual = json.loads(subprocess.check_output([node, '--input-type=module', '-e', script, url],
                                                           cwd=root, timeout=30))
                require(actual == expected, 'Compiled consumer differs from the original stream')
                result['sdks'][sdk] = dict(sdk_types_sha256=sha(pkg / TYPES), previous_missing=missing,
                                           strict_compiled=True, observed=actual)
        require(dict(counts) == {'compaction': 2}, 'Missing SDK replay')
        result['http_replays'] = counts['compaction']
    return result


def verify(result):
    body, _, expected = wire()
    previous = json.loads(PREVIOUS.read_bytes())
    require(result['compiler'] == previous['compiler'] and result['compiler_sha256'] == previous['compiler_sha256']
            and result['reader_sha256'] == sha(ROOT / READER) and set(result['sdks']) == set(VERSIONS) and
            result['checked_discriminants'] == observed_tags() and len(observed_tags()) == 49 and
            result['http_replays'] == 2 and result['wire_sha256'] == hashlib.sha256(body).hexdigest(),
            'Unexpected consumer, compiler or HTTP source')
    for sdk, row in result['sdks'].items():
        require(row['sdk_types_sha256'] == previous['sdks'][sdk]['sdk_types_sha256'] and row['strict_compiled']
                and row['previous_missing'] == (sdk == 'node-6.34.0') and row['observed'] == expected,
                'SDK outcome changed for ' + sdk)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk-plan', type=Path)
    parser.add_argument('--tsc', type=Path)
    args = parser.parse_args()
    if bool(args.sdk_plan) != bool(args.tsc):
        parser.error('Use --sdk-plan and --tsc together to recompile and replay')
    report = (capture(json.loads(args.sdk_plan.read_bytes()), args.tsc.resolve()) if args.sdk_plan else
              json.loads((HERE / 'node.json').read_bytes()))
    verify(report)
    print(json.dumps(report, indent=2))
