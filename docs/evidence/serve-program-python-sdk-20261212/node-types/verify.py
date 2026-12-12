"""Compile a programmatic Responses consumer and replay its original Thor bytes."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
DECLARATION = Path('tools/serve_responses/stream_client.d.mts')
CAPTURE = HERE.parents[1] / 'serve-program-python-20261212/execution-wire.json.gz'
COMPILER_RECORD = HERE.parents[1] / 'serve-node-compaction-type-20261212/node.json'
VERSIONS = ('node-6.34.0', 'node-7.47.0')
SDK_TYPES = 'resources/responses/responses.d.mts'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expected():
    wire = json.loads(gzip.decompress(CAPTURE.read_bytes()))
    response = json.loads(wire['stored'])
    items = {item['type']: item for item in response['output']}
    parent = items['program']['call_id']
    value = items['program_output']['result']
    child = items['code_interpreter_call']
    assert items['program_output']['call_id'] == parent and value == child['outputs'][0]['logs'].strip()
    result = dict(id=response['id'], parent=parent, child=child['id'], container=child['container_id'], answer=value)
    frames = [json.loads(line[6:]) for line in wire['replay'].splitlines() if line.startswith('data: {')]
    assert frames[-1]['response'] == response
    return dict(stored=result, frames=len(frames), programItems=[
        dict(type=e['item']['type'], parent=e['item']['call_id']) for e in frames
        if e['type'] == 'response.output_item.done' and e['item']['type'] in ('program', 'program_output')
    ], terminal=result)


def capture(plan, compiler):
    pins = json.loads(COMPILER_RECORD.read_bytes())
    node = plan['node']
    version = subprocess.check_output([node, compiler, '--version'], text=True).strip()
    assert version == pins['compiler'] and sha(compiler.parents[1] / 'lib/_tsc.js') == pins['compiler_sha256']
    result = dict(compiler=version, compiler_sha256=pins['compiler_sha256'],
                  declaration_sha256=sha(ROOT / DECLARATION), wire_sha256=sha(CAPTURE), sdks={})
    source = (HERE / 'consumer.mts').read_text()
    for sdk in VERSIONS:
        pkg = Path(plan['sdks'][sdk]).resolve()
        assert sdk == 'node-' + json.loads((pkg / 'package.json').read_bytes())['version']
        assert sha(pkg / SDK_TYPES) == pins['sdks'][sdk]['sdk_types_sha256']
        with tempfile.TemporaryDirectory(dir=ROOT / 'build') as tmp:
            root = Path(tmp)
            (root / 'node_modules').mkdir()
            (root / 'node_modules/openai').symlink_to(pkg, target_is_directory=True)
            declaration = root / DECLARATION
            declaration.parent.mkdir(parents=True)
            shutil.copyfile(ROOT / DECLARATION, declaration)
            folder = root / HERE.relative_to(ROOT)
            folder.mkdir(parents=True)
            consumer = folder / 'consumer.mts'
            consumer.write_text(source.replace('ProgramResponse<Response>', 'Response')
                                      .replace('ProgramStreamEvent<ResponseStreamEvent>', 'ResponseStreamEvent'))
            flags = [node, compiler, '--strict', '--pretty', 'false', '--target', 'ES2022', '--module',
                     'NodeNext', '--moduleResolution', 'NodeNext', '--rootDir', root, '--outDir', root / 'out']
            raw = subprocess.run([*flags, '--noEmit', consumer], capture_output=True, text=True, timeout=60)
            missing = sdk == 'node-6.34.0'
            assert (raw.returncode != 0) == missing, raw.stdout
            if missing:
                assert all(token in raw.stdout for token in ('program_output', 'TS2367', 'allowed_callers')), raw.stdout
            consumer.write_text(source)
            controls = (HERE / 'controls.mts').read_text()
            if not missing:
                controls += ("\nimport type { Response, ResponseStreamEvent } from "
                             "'openai/resources/responses/responses.mjs';\n"
                             "declare const response: Resource, event: StreamEvent;\n"
                             "const native: Response = response; const original: ResponseStreamEvent = event;\n")
            check = folder / 'controls.mts'
            check.write_text(controls)
            subprocess.run([*flags, consumer, check], check=True, timeout=60)
            script = root / 'replay.mjs'
            shutil.copyfile(HERE / script.name, script)
            compiled = (root / 'out' / consumer.relative_to(root)).with_suffix('.mjs')
            observed = json.loads(subprocess.check_output([node, script, compiled.as_uri(), CAPTURE], timeout=30))
            result['sdks'][sdk] = dict(sdk_types_sha256=sha(pkg / SDK_TYPES), native_compiled=not missing,
                                       compatible_compiled=True, rejected_controls=4, observed=observed)
    return result


def verify(result):
    pins = json.loads(COMPILER_RECORD.read_bytes())
    assert result['declaration_sha256'] == sha(ROOT / DECLARATION) and result['wire_sha256'] == sha(CAPTURE)
    assert (result['compiler'], result['compiler_sha256']) == (pins['compiler'], pins['compiler_sha256'])
    original = expected()
    assert original['frames'] == 36 and [i['type'] for i in original['programItems']] == ['program', 'program_output']
    assert set(result['sdks']) == set(VERSIONS)
    for sdk, row in result['sdks'].items():
        assert row['sdk_types_sha256'] == pins['sdks'][sdk]['sdk_types_sha256']
        assert row['native_compiled'] is (sdk == 'node-7.47.0') and row['compatible_compiled']
        assert row['rejected_controls'] == 4 and row['observed'] == original


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk-plan', type=Path)
    parser.add_argument('--tsc', type=Path)
    args = parser.parse_args()
    if bool(args.sdk_plan) != bool(args.tsc):
        parser.error('Pass the SDK plan and compiler together to repeat the capture')
    result = (capture(json.loads(args.sdk_plan.read_bytes()), args.tsc.resolve()) if args.sdk_plan
              else json.loads((HERE / 'node.json').read_bytes()))
    verify(result)
    print(json.dumps(result, indent=2))
