"""Rebuild the private client tree only after checking archive identity and contents."""
from hashlib import sha256
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SUITE = HERE.parent / 'serve-registered-actions-20261223'
sys.path.insert(0, str(ROOT))
from tools.ci import client_handoff as clients


def verify():
    read = lambda path: json.loads((path / 'readback.json').read_bytes())
    current = read(HERE)
    assert current['final_archive_sha256'] == '7d7fa2a30598f463d9c3e9be49b059d8c05969ce5a6991714e2c114da6889807'
    digest = current['final_archive_sha256']
    guide = (HERE / 'README.md').read_text()
    assert f'build/clients/{digest}/{clients.FOLLOWUP_PACKAGE}' in guide and f'`{digest}`' in guide
    assert current['source_commit'] == 'd05b693154f6bc00697b9f0a4e54b1f73efabf12'
    previous = read(HERE.parent / 'serve-history-package-20261223')
    chat = read(HERE.parent / 'serve-registered-action-reader-20261223')
    assert current['previous_archive_sha256'] == previous['final_archive_sha256']
    assert set(current['files']) == set(previous['files']) == set(clients.FOLLOWUP_FILES)
    changed = sorted(f for f, h in current['files'].items() if previous['files'][f] != h)
    assert changed == current['changed'] == sorted(
        ['tools/serve_responses/'+name+'.'+ext for name in ('stream_client','tool_input_recovery')
         for ext in ('py', 'mjs', 'd.mts')] + ['tools/serve_responses/write_client.'+ext for ext in ('py','mjs')])
    for name in set(current['files']) & set(chat['files']):
        assert current['files'][name] == chat['files'][name]
    print('10 files, eight updated files, shared readers match')
    return current


def replay(proof, archive, sdk, tsc):
    raw = Path(archive).read_bytes()
    clients.verify_archive(io.BytesIO(raw), proof['final_archive_sha256'], proof['files'])
    suite = runpy.run_path(str(SUITE / 'verify.py'))
    groups = suite['verify']()
    with tempfile.TemporaryDirectory(dir=Path(archive).resolve().parent) as tmp:
        root = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            for name, digest in proof['files'].items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(tar.extractfile(name).read())
                assert sha256(path.read_bytes()).hexdigest() == digest
        check = root / SUITE.relative_to(ROOT) / 'contract.mts'
        check.parent.mkdir(parents=True)
        check.write_bytes((HERE.parent / 'serve-prompt-references-20261223' / 'contract.mts').read_bytes())
        subprocess.run(['node', str(Path(tsc).resolve()), '--strict', '--exactOptionalPropertyTypes',
                        '--module', 'NodeNext', '--target', 'ES2022', '--noEmit', check],
                       cwd=root, check=True, timeout=60)
        # The example is an application consumer, shipped only as source.
        # No other files from the checkout may supply the Responses reader.
        for name in ('chat_client.py','deadline_http.py','response_project_title.py','js/chat_client.mjs',
                     'js/node_transport.mjs','js/response_project_title.mjs'):
            relative = Path('tools/examples')/name
            (root/relative).parent.mkdir(parents=True, exist_ok=True)
            (root/relative).write_bytes((ROOT/relative).read_bytes())
        for samples, expected in groups:
            assert suite['collect'](root, json.loads(Path(sdk).read_bytes()), samples) == expected
    print('Isolated clients matched all operations and TypeScript checks')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Use assertions')
    result = verify()
    if len(sys.argv) == 4:
        replay(result, *sys.argv[1:])
    elif len(sys.argv) != 1:
        raise SystemExit('Optionally pass the archive, SDK map and tsc script under a lease')
