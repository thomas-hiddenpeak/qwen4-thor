"""Exercise actual package preparation in a private directory. No engine starts."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
import subprocess
import sys
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_service import package as pkg
from tools.serve_service.test_service import PackageTests
from tools.serve_audit.refresh_release_handoff import verify_registration


def inspect(build):
    pub = pkg.read(HERE.parent/'serve-combined-delivery-20261217/issued.json')['publication']
    verify_registration(build, pub, stopped_handoff=True)
    records = {}
    paired = (build/'service').resolve(strict=True).parents[1]
    for role in ('primary', 'fallback'):
        bundle = paired/role/'bundle'
        assert pkg.sha(bundle/'manifest.json') == pub[role]
        engine = pkg.read(bundle/'manifest.json')['engine_manifest_sha256']
        files = pkg.verify_response_readers(bundle/'engine', engine)
        records[role] = dict(bundle=pub[role], engine=engine, files=files)
    state = build/'service-native-state'
    protected = {str(p.relative_to(state)):pkg.sha(p) for p in state.rglob('*') if p.is_file() and
                 (p == state/'ledger.json' or p.relative_to(state).parts[0].startswith(('client-', 'outer-recovery')))}
    assert len(protected) == pub['protected_files'] == 13
    return dict(arch=platform.machine(), model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
                registered=pub['publication_revision'], desired=pub['desired'], packages=records,
                protected=sha256(json.dumps(protected, sort_keys=True).encode()).hexdigest())


def prepare(work, stream, program):
    work.mkdir(mode=0o700)
    test = PackageTests()
    test.root = work
    args = test.fixture()
    release = args[1]
    meta = pkg.read(release)
    meta['chat_protocol']['responses'] = dict(stream=stream, compaction=dict(enabled=True),
                                            programmatic_tools=dict(enabled=program))
    pkg.save(release, meta)
    results = {}
    for name in ('first', 'repack'):
        out = work/name
        with patch.object(pkg, 'ROOT', ROOT if name == 'first' else work/'first/source'):
            built = pkg.prepare(*args, out, repository=ROOT)
        pin = built['manifest_sha256']
        manifest = pkg.read(out/'manifest.json')
        files = pkg.verify_response_readers(out, pin)
        results[name] = dict(files=files, version=manifest.get('response_sdk_readers_version', 1),
                             terminal=manifest.get('response_terminal_sdk_readers', {}))
        assert all(pkg.sha(ROOT/k) == v for k, v in files.items())
    assert results['first'] == results['repack']
    return results


def load_probe(plan, folder, stream):
    # An isolated import checks transitive dependencies, with no checkout on sys.path.
    py = """import sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root))
import compact_client
stream, writer = compact_client._compact_helpers()
for module in (compact_client, stream, writer):
    assert Path(module.__file__).parent == root
"""
    js = """import {pathToFileURL} from 'node:url';
const mod = await import(pathToFileURL(process.argv[1]));
if (typeof mod.compactWindow !== 'function') throw new Error('no compact client');
"""
    result = {}
    for key, cmd, missing in [
            ('python', [plan['python-3.55.1'], '-IB', '-c', py, folder], b'write_client.py' if stream else b'stream_client.py'),
            ('node', ['node','--input-type=module', '-e', js, folder/'compact_client.mjs'], b'compact_client.mjs')]:
        run = subprocess.run(cmd, cwd=folder, capture_output=True, timeout=20)
        if run.returncode:
            assert missing in run.stderr, run.stderr.decode()[-400:]
        result[key] = 'missing ' + missing.decode() if run.returncode else 'ok'
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ('build', 'sdk', 'work'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args()
    dest = args.work.resolve()
    assert dest.is_relative_to(ROOT/'.q4t-work'/HERE.name) and not dest.exists()
    before = inspect(args.build)
    dest.mkdir(mode=0o700)
    data = dict(host=before, source=pkg.sha(ROOT/'tools/serve_service/package.py'), layouts={})
    for key, stream, program in [('stream', True, True), ('compact', False, False)]:
        entry = prepare(dest/key, stream, program)
        entry['load'] = load_probe(pkg.read(args.sdk), dest/key/'repack/clients/tools/serve_responses', stream)
        print(key, entry['load'], len(entry['first']['files']))
        data['layouts'][key] = entry
    assert inspect(args.build) == before
    (dest/'result.json').write_text(json.dumps(data, indent=2)+'\n')
