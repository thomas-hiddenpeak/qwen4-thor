"""Exercise an extracted, commit-pinned client without an installed q4t service."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent
ASSISTANTS = BASE / 'serve-assistant-content-20261215'
HISTORY = BASE / 'serve-assistant-stream-binding-20261214'
RESPONSES = BASE / 'serve-response-terminal-20261215'
MCP = BASE / 'serve-rev786-handoff-20261215'
READERS = Path('tools/serve_responses')
MEMBERS = ['LICENSE', *(str(READERS / ('stream_client.' + suffix)) for suffix in ('py', 'mjs', 'd.mts'))]
SOURCE = 'f0bdfb599a75a91cb0aff4b3e5788aa364033a5a'
BUNDLE = 'd5e384ddcc69012659c89c6afc5bae6608365292407432881e87434721d2a715'
CASES = {
    'reasoning': (RESPONSES / 'replay.py', RESPONSES / 'replay.json', 'tool', 'sse/body_delta'),
    'citation': (RESPONSES / 'citations.py', RESPONSES / 'citations.json', 'file_lookup', 'file/changed'),
    'directory': (BASE / 'serve-response-mcp-directory-20261215/replay.py', MCP / 'directory.json',
                  'resume', 'sse/wrong_id'),
    'result': (BASE / 'serve-response-mcp-result-20261215/replay.py', MCP / 'result.json',
               'approved', 'sse/wrong_output'),
    'policy': (BASE / 'serve-response-mcp-policy-20261215/replay.py', RESPONSES / 'policy.json',
               'direct', 'json/wrong_name'),
}
RUNS = ('tool_submit', 'device_cancelled', 'file_search',
        'missing_middle', 'cancelled_refusal', 'citation_delta_id')


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def unpack(archive, dest):
    if sha(archive) != BUNDLE:
        raise ValueError('Unexpected archive digest')
    with tarfile.open(archive) as tar:
        if tar.pax_headers.get('comment') != SOURCE:
            raise ValueError('Unexpected archive origin')
        members = [member for member in tar if not member.isdir()]
        assert sorted(m.name for m in members) == sorted(MEMBERS)
        for member in members:
            assert member.isfile()
            path = dest / member.name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as output:
                output.write(tar.extractfile(member).read())
            assert sha(path) == sha(ROOT / member.name)


def check_runs(work, sdk, plan, actor, compiler):
    path = Path(plan['sdks'][sdk])
    target = work / sdk
    runner = target / 'docs/evidence/run'
    runner.mkdir(parents=True)
    audit = target / 'tools/serve_audit'
    audit.mkdir(parents=True)
    (target / READERS).symlink_to(work / 'client' / READERS, target_is_directory=True)
    if sdk.startswith('python'):
        shutil.copy(ROOT / 'tools/serve_audit/assistant_stream_reader.py', audit)
        shutil.copy(HISTORY / 'replay.py', runner)
        command = [path, '-IBWignore', runner / 'replay.py']
    else:
        shutil.copy(HISTORY / 'replay.mjs', runner)
        command = [plan['node'], runner / 'replay.mjs', path]
        (runner / 'node_modules').mkdir()
        (runner / 'node_modules/openai').symlink_to(path.resolve(), target_is_directory=True)
        shutil.copy(HISTORY / 'consumer.mts', runner)
        shutil.copy(work / 'client' / READERS / 'stream_client.d.mts', runner)
        subprocess.run([plan['node'], compiler, '--strict', '--noEmit', '--pretty', 'false',
                        '--target', 'ES2022', '--module', 'NodeNext', runner / 'consumer.mts'],
                       check=True, timeout=90)
    normal, changes = actor['augmented'](sdk)
    data = {k: (normal | changes)[k] for k in RUNS}
    raw = subprocess.check_output(command, cwd=target, input=json.dumps(data).encode(), timeout=90)
    return json.loads(raw)


def qualify(archive, plan, compiler, work):
    unpack(archive, work / 'client')
    tampered = work / 'copy.tar.gz'
    tampered.write_bytes(archive.read_bytes() + b'\x00')
    try:
        unpack(tampered, work / 'tampered')
    except ValueError as exc:
        assert str(exc) == 'Unexpected archive digest' and not (work / 'tampered').exists()
    else:
        raise AssertionError('Bad archive accepted')
    actor = runpy.run_path(str(ASSISTANTS / 'cases.py'))
    sdks = actor['SDKS']
    rows = {}
    for label, (script, _, good, bad) in CASES.items():
        fixtures = runpy.run_path(str(script))['cases']()
        for key in (good, bad):
            rows[label + '/' + key] = fixtures[key]
    driver = runpy.run_path(str(BASE / 'serve-responses-usage-reader-20261215/replay.py'))
    responses = driver['capture'](plan, work / 'client' / READERS, rows)
    with ThreadPoolExecutor(max_workers=3) as pool:
        runs = dict(zip(sdks, pool.map(lambda sdk: check_runs(work, sdk, plan, actor, compiler), sdks)))
    version = subprocess.check_output([plan['node'], compiler, '--version'], text=True).strip()
    return dict(source=SOURCE, sha256=BUNDLE, bytes=archive.stat().st_size,
                members={n: sha(work / 'client' / n) for n in MEMBERS}, rejected_modified_copy=True,
                responses=responses, assistants=runs, typescript=version, model_loads=0)


if __name__ == '__main__':
    package, plan_file, tsc, destination = map(Path, sys.argv[1:])
    with tempfile.TemporaryDirectory(dir=ROOT / 'build') as scratch:
        result = qualify(package, read(plan_file), tsc, Path(scratch))
    with destination.open('x') as dest:
        json.dump(result, dest, indent=2)
        dest.write('\n')
