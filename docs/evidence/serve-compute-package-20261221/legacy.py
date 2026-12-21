"""Repackage both earlier fixture inventories with the new host logic."""
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_service import package as pkg


def check(folder):
    out = {}
    for phase in ('before', 'after'):
        for layout in ('stream', 'compact'):
            base = folder/phase/layout
            parent = base/'repack'
            engine = parent
            if phase == 'before':
                engine = base/'legacy'
                with patch.object(pkg, 'ROOT', parent/'source'):
                    receipt = pkg.prepare(base/'fake-q4t', base/'release.json', base/'model',
                                          engine, repository=ROOT)
                assert receipt['manifest_sha256'] == pkg.sha(engine/'manifest.json')
            verified = json.loads(subprocess.check_output(
                [sys.executable, '-IB', engine/'source/tools/serve_service/service.py', 'verify-clients',
                 '--package', engine, '--manifest-sha256', pkg.sha(engine/'manifest.json')],
                cwd=engine, timeout=30))
            assert verified == pkg.verify_response_readers(parent, pkg.sha(parent/'manifest.json'))
            assert verified == {str(p.relative_to(engine/'clients')): pkg.sha(p)
                                for p in (engine/'clients').rglob('*') if p.is_file()}
            assert pkg.read(engine/'manifest.json').get('response_sdk_readers_version', 1) == (
                1 if phase == 'before' else 2)
            out[phase+'/'+layout] = verified
    return out


if __name__ == '__main__':
    folder = Path(sys.argv[1]).resolve(strict=True)
    assert folder == ROOT/'.q4t-work'/HERE.name
    result = check(folder)
    (folder/'cli.json').write_text(json.dumps(result, indent=2)+'\n')
    print({k:len(v) for k,v in result.items()})
