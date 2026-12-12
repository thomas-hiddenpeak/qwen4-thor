"""Check the SDK matrix or reproduce it with installed SDKs and TypeScript."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from package_inputs import compare

TERMINALS = HERE.parent / 'serve-assistant-message-terminals-20261213/sdk-inputs.json.gz'
OLD_RUNS = TERMINALS.parent / 'before.jsonl.gz'
TOOL_LEGS = HERE.parent / 'serve-assistant-streams-20261205/wire.json.gz'
CLIENTS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
           'node-6.34.0', 'node-7.47.0')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def archive(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def source_cases(sdk):
    cases = {}
    for name, row in archive(TERMINALS).items():
        run, message = row['run'], row['message']
        cases[name] = dict(operation='create', path='/v1/threads/runs',
                           request=dict(assistant_id=run['assistant_id'], stream=True),
                           sse=row['sse'], run=run, messages=[message] if message else [])
    for line in gzip.decompress(OLD_RUNS.read_bytes()).splitlines():
        row = json.loads(line)
        if row['case'] in ('run_cancelled', 'run_failed'):
            run = row['run']
            cases.setdefault('missing_' + row['case'], dict(operation='create', path='/v1/threads/runs',
                request=dict(assistant_id=run['assistant_id'], stream=True), run=run,
                sse=row['wire'].split('\r\n\r\n', 1)[1], missing_terminal=True))
    actor = archive(TOOL_LEGS)[sdk]
    for leg, (operation, packet) in enumerate((('create', 1), ('submit', 3), ('stream', 4))):
        capture = actor['http'][packet]
        assert hashlib.sha256(capture['response'].encode()).hexdigest() == capture['response_sha256']
        result = actor['sdk_result']['streams'][leg]
        cases['tool_' + operation] = dict(operation=operation, sse=capture['response'],
            path=actor['sdk_result']['requests'][packet]['path'],
            request=json.loads(capture['request']), run=result['run'], steps=result['steps'])
    for row in cases.values():
        ends, created, seen = [], {}, set()
        for block in row['sse'].replace('\r\n', '\n').split('\n\n'):
            if not block.startswith('event: ') or block.startswith('event: done\n'):
                continue
            event, body = block.split('\n')
            data = json.loads(body.removeprefix('data: '))
            if event in ('event: thread.message.completed', 'event: thread.message.incomplete'):
                ends.append(data)
            if event == 'event: thread.run.step.created':
                created[data['id']] = None
            if event.startswith('event: thread.run.step.'):
                seen.add(data['id'])
        # The interrupted cases also have separately captured public GET bodies.
        assert row.setdefault('messages', ends) == ends
        ids = row.setdefault('steps', list(created))
        assert len(ids) == len(set(ids)) and set(created) <= set(ids) <= seen
    assert len(cases) == 19
    return cases


def typescript(node, compiler, package):
    with tempfile.TemporaryDirectory(dir=ROOT / 'build') as temporary:
        work = Path(temporary)
        (work / 'node_modules').mkdir()
        (work / 'node_modules/openai').symlink_to(package.resolve(), target_is_directory=True)
        shutil.copy(HERE / 'consumer.mts', work)
        shutil.copy(ROOT / 'tools/serve_responses/stream_client.d.mts', work)
        result = subprocess.run([node, compiler, '--strict', '--noEmit', '--pretty', 'false', '--target',
                                 'ES2022', '--module', 'NodeNext', work / 'consumer.mts'],
                                capture_output=True, text=True, timeout=90)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)


def reproduce(plan, compiler):
    def replay(sdk):
        path = Path(plan['sdks'][sdk])
        if sdk.startswith('python'):
            cmd = [path, '-IBWignore', HERE / 'replay.py']
        else:
            cmd = [plan['node'], HERE / 'replay.mjs', path]
            typescript(plan['node'], compiler, path)
        output = subprocess.check_output(cmd, input=json.dumps(source_cases(sdk)).encode(), timeout=90)
        return sdk, json.loads(output)

    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(replay, CLIENTS))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk-plan', type=Path)
    parser.add_argument('--tsc', type=Path)
    args = parser.parse_args()
    if bool(args.sdk_plan) != bool(args.tsc):
        parser.error('--sdk-plan and --tsc are used together')
    if args.sdk_plan:
        plan = json.loads(args.sdk_plan.read_bytes())
        observed = reproduce(plan, args.tsc)
    else:
        observed = json.loads((HERE / 'matrix.json').read_bytes())['sdks']
    assert set(observed) == set(CLIENTS)
    for sdk, result in observed.items():
        language, version = sdk.split('-', 1)
        assert result['version'] == version
        expected = {name: dict(messages=len(row['messages']), status=row['run']['status'],
                               requests=2 if language == 'python' else 1)
                    for name, row in source_cases(sdk).items()}
        for name in ('missing_run_cancelled', 'missing_run_failed'):
            expected[name]['messages'] = 'missing_terminal'
        assert result['cases'] == expected
    summary = dict(terminal_inputs_sha256=sha(TERMINALS), tool_inputs_sha256=sha(TOOL_LEGS),
        old_inputs_sha256=sha(OLD_RUNS),
        compiler_version='Version 5.9.3', sdks=observed)
    if args.sdk_plan:
        assert subprocess.check_output([plan['node'], args.tsc, '--version'], text=True).strip() == summary['compiler_version']
        print(json.dumps(summary, indent=2))
    else:
        assert summary == json.loads((HERE / 'matrix.json').read_bytes())
        assert compare(False) == json.loads((HERE / 'package-inputs.json').read_bytes())
        before = json.loads((HERE / 'before.json').read_bytes())
        previous_node = json.loads((TERMINALS.parent / 'clients.json').read_bytes())['node-6.34.0']['cases']
        for name, row in before['cases'].items():
            assert row['node_6_34_native_snapshot'] == previous_node[name]['snapshot']
            expected = archive(TERMINALS)[name]['message']
            assert row['stored'] == (expected['status'] if expected else None)
        assert before['cases']['device_cancelled']['returned'] == before['cases']['run_failed']['returned'] == []
        assert before['cases']['cancelled']['error'] == 'No run steps found'
        assert before['cases']['completed']['returned'] == ['completed']
        print('Verified 17 accepted and two rejected original streams per SDK in Python sync/async and Node.')


if __name__ == '__main__':
    main()
