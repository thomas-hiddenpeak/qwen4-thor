"""Prepare isolated packages on Thor and use their own verification commands."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import platform
import runpy
import subprocess
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = Path.cwd().resolve()
sys.path.insert(0, str(ROOT))
from tools.serve_service import package as pkg
from tools.serve_service.test_service import PackageTests

BASE = 'e2e9f8a754fc9fe74aec522243d2b805fa4d70c2c5cf39c75f244e0f62f99278'


def verify(package, receipt):
    digest = receipt['manifest_sha256']
    manifest = pkg.read(package/'manifest.json')
    assert pkg.sha(package/'manifest.json') == digest
    check = subprocess.check_output(
        [sys.executable, '-IB', package/'source/tools/serve_service/service.py', 'verify-clients',
         '--package', package, '--manifest-sha256', digest], cwd=package, timeout=30)
    files = json.loads(check)
    assert files == pkg.verify_response_readers(package, digest)
    clients = package/'clients'
    assert files == {str(p.relative_to(clients)): pkg.sha(p)
                     for p in clients.rglob('*') if p.is_file()}
    assert all(pkg.sha(ROOT/name) == pin for name, pin in files.items())
    return dict(files=files, terminal=manifest.get('response_terminal_sdk_readers_version'),
                compute=manifest.get('response_sdk_readers_version'))


def run_clients(clients, sdk, fixture, missing):
    directory = clients/'tools/serve_responses'
    rows = {}
    for name, location in sdk.items():
        python = name.startswith('python-')
        cmd = ([location, '-IB', HERE/'clients.py', directory] if python else
               ['node', HERE/'clients.mjs', directory, location])
        result = subprocess.run(cmd, input=json.dumps(fixture), text=True, cwd=directory,
                                capture_output=True, timeout=40)
        if missing:
            error = ("No module named 'write_client'" if python else 'ERR_MODULE_NOT_FOUND')
            assert result.returncode and error in result.stderr and 'write_client' in result.stderr
            rows[name] = 'missing write_client'
            continue
        if result.returncode:
            raise RuntimeError(name + '\n' + result.stderr[-1800:])
        rows[name] = json.loads(result.stdout)
        assert rows[name]['version'] == name.split('-')[1]
    return rows


def run(mode, sdk, scratch):
    source = pkg.sha(ROOT/'tools/serve_service/package.py')
    assert mode in ('old', 'new') and (mode == 'old') == (source == BASE)
    fixture = runpy.run_path(str(HERE.parent/'serve-response-control-targets-20261218/cases.py'))['fixtures']()
    fixture['rows'] = [r for r in fixture['rows'] if r['name'] in ('recover', 'stream')]
    data = dict(arch=platform.machine(), model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
                packager=source, node=subprocess.check_output(['node', '-v'], text=True).strip())
    with tempfile.TemporaryDirectory(dir=scratch) as temp:
        test = PackageTests()
        work = test.root = Path(temp).resolve()
        args = test.fixture()
        meta = pkg.read(args[1])
        meta['chat_protocol']['responses'] = dict(stream=True, compaction=dict(enabled=False))
        pkg.save(args[1], meta)
        for stage in ('first', 'repack'):
            out = work/stage
            with patch.object(pkg, 'ROOT', ROOT if stage == 'first' else work/'first/source'):
                built = pkg.prepare(*args, out, repository=ROOT)
            layout = verify(out, built)
            assert pkg.read(out/'q4t.release.json')['chat_protocol']['responses'] == meta['chat_protocol']['responses']
            print(mode, stage, len(layout['files']), flush=True)
            data[stage] = dict(layout=layout, results=run_clients(out/'clients', sdk, fixture, mode == 'old'))
        assert data['first'] == data['repack']
    return data


if __name__ == '__main__':
    mode, plan = sys.argv[1:]
    work = ROOT/'.q4t-work'/HERE.name
    work.mkdir(exist_ok=True, mode=0o700)
    data = run(mode, json.loads(Path(plan).read_bytes()), work)
    raw = json.dumps(data, sort_keys=True, separators=(',', ':')).encode()
    (work/(mode+'.json.gz')).write_bytes(gzip.compress(raw, mtime=0))
    print(mode, sha256(raw).hexdigest())
