"""Test both directions between two reviewed packages on an isolated host directory."""
from pathlib import Path
import hashlib
import json
import platform
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
old, new, node, stage = map(Path, sys.argv[1:])
stage.mkdir(mode=0o700)
versions = {'old': old, 'new': new}
agents = runpy.run_path(str(HERE / 'cases.py'))['cases']()
files = runpy.run_path(str(HERE.parent / 'serve-file-search-receipts-20261216/cases.py'))['cases']()
fixture = {'agent': agents['ordinary-stream'], 'ordinary': files['included-sse']}
languages = {'python': [sys.executable, '-IB', HERE / 'checkpoint.py'], 'node': [node, HERE / 'checkpoint.mjs']}
report = dict(arch=platform.machine(), model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
              versions={}, saves={}, checks={})
for tag, path in versions.items():
    expected = json.loads(((HERE.parent / 'serve-hosted-output-readers-20261216' if tag == 'old' else HERE)
                           / 'readback.json').read_bytes())
    for key, digest in expected['files'].items():
        assert hashlib.sha256((path / key).read_bytes()).hexdigest() == digest
    report['versions'][tag] = expected['final_archive_sha256']


def invoke(tag, lang, record, saved, op):
    cmd = [*languages[lang], versions[tag] / 'tools/serve_responses', saved, op]
    return subprocess.check_output(cmd, input=json.dumps(record).encode(), timeout=10).decode().strip()


for kind, record in fixture.items():
    for source in versions:
        for writer in languages:
            label = '-'.join([kind, source, writer])
            saved = stage / label
            invoke(source, writer, record, saved, 'save')
            content = saved.read_bytes()
            report['saves'][label] = hashlib.sha256(content).hexdigest()
            for target in versions:
                for reader in languages:
                    result = invoke(target, reader, record, saved, 'read')
                    report['checks']['-'.join([label, target, reader])] = result
                    assert saved.read_bytes() == content
                    assert result == ('held-and-read-stored' if kind == 'agent' and target != source else 'resumed')
print(json.dumps(report, indent=2))
