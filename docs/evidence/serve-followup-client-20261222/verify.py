"""Compare isolated tool follow-up package reads with the verified source client."""
from concurrent.futures import ThreadPoolExecutor
import gzip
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
sys.path.insert(0, str(ROOT))
from tools.ci import client_handoff as distro

KEY = runpy.run_path(str(HERE.parent / 'serve-tool-key-inputs-20261222' / 'verify.py'))
KNOWN = KEY['PRIOR']
PROOF = json.loads((HERE/'readback.json').read_bytes())
PYTHON = """
import runpy, sys
from pathlib import Path
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
for name in ('stream_client', 'write_client', 'tool_input_recovery'):
    module = sys.modules['tools.serve_responses.' + name]
    assert Path(module.__file__).resolve() == Path(sys.argv[1], 'tools/serve_responses', name + '.py')
"""


def exercise(directory, cases, package, sdk):
    # The driver runs outside both the repository import path and the SDK tree.
    # Node's existing drivers import the modules from absolute file URLs.
    payload = KEY['canonical'](cases)

    def run(name):
        cmd = ([sdk[name], '-IB', '-c', PYTHON, directory/'client.py', package]
               if name.startswith('python-') else
               ['node', directory/'client.mjs', package, sdk[name]])
        return json.loads(subprocess.check_output(cmd, input=payload, cwd=package, timeout=90))

    versions = KNOWN['VERSIONS']
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(versions, pool.map(run, versions), strict=True))


def sdk_paths(value):
    if not isinstance(value, dict) or set(value) != set(KNOWN['VERSIONS']):
        raise ValueError('Expected all six SDK paths')
    for name, entry in value.items():
        if not isinstance(entry, str) or not Path(entry).is_absolute():
            raise ValueError(f'Expected an absolute path for {name}')
        path = Path(entry)
        if name.startswith('python-'):
            if not path.is_file():
                raise ValueError(f'Missing interpreter for {name}')
        elif not all((path / item).is_file() for item in ('index.mjs', 'package.json')):
            raise ValueError(f'Missing SDK directory for {name}')
    return value


def compare(package, sdk):
    report = {}
    for route, reference, directory in [('key', KEY, KEY['HERE']),
                                        ('known', KNOWN, KNOWN['PREVIOUS']['HERE'])]:
        cases = reference['BUILD']['cases']()
        original = json.loads(gzip.decompress(reference['DATA'].read_bytes()))['records']
        records = exercise(directory, cases, package, sdk) if sdk is not None else original
        if route == 'key':
            reference['check'](cases, records)
        else:
            reference['verify'](records, cases)
        data = KEY['canonical'](records)
        assert data == KEY['canonical'](original)
        report[route] = dict(cases=len(cases)*20, records_sha256=sha256(data).hexdigest())
    return dict(archive=PROOF['final_archive_sha256'], routes=report)


def main():
    files = PROOF['files']
    assert set(files) == set(distro.FOLLOWUP_FILES)
    if len(sys.argv) == 1:
        for invalid in (None, [], {}, dict.fromkeys(KNOWN['VERSIONS'], '')):
            try:
                sdk_paths(invalid)
            except ValueError:
                continue
            raise AssertionError('Invalid SDK table accepted for collection')
        assert compare(None, None) == json.loads((HERE/'observed.json').read_bytes())
        return
    if len(sys.argv) != 3:
        raise SystemExit('Pass the qualified archive and the SDK path table, or neither')
    archive, settings = map(Path, sys.argv[1:])
    sdk = sdk_paths(json.loads(settings.read_bytes()))
    raw = archive.read_bytes()
    distro.verify_archive(io.BytesIO(raw), PROOF['final_archive_sha256'], files)
    with tempfile.TemporaryDirectory(dir=archive.resolve().parent) as tmp:
        package = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as members:
            for path, digest in files.items():
                item = package / path
                item.parent.mkdir(parents=True, exist_ok=True)
                item.write_bytes(members.extractfile(path).read())
                assert sha256(item.read_bytes()).hexdigest() == digest
        record = compare(package, sdk)
    (HERE/'observed.json').write_text(json.dumps(record, indent=2) + '\n')


if __name__ == '__main__':
    main()
