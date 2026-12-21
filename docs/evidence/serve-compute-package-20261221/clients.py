"""Check the client copies in the repacked fixture, outside the checkout imports."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
PREV = HERE.parent/'serve-compute-selectors-20261221'
ROOT = HERE.parents[2]


def check(work, sdk, compiler):
    reference = json.load(gzip.open(PREV/'observed.json.gz'))
    collect = runpy.run_path(str(PREV/'replay.py'))['collect']
    report = {}
    with tempfile.TemporaryDirectory(dir=work) as temp:
        # The pinned Python probe also adds its fourth parent to sys.path.
        # Place that parent inside this temporary directory, away from ROOT.
        stage = Path(temp)/'parent'/'inner'/'probes'
        stage.mkdir(parents=True)
        assert stage.parents[2] == Path(temp)
        for name in ('probe.py', 'probe.mjs'):
            shutil.copyfile(PREV/name, stage/name)
        collect.__globals__['HERE'] = stage
        for layout in ('stream', 'compact'):
            folder = work/layout/'repack/clients/tools/serve_responses'
            result = collect(sdk, folder)
            assert result == reference
            raw = json.dumps(result, sort_keys=True, separators=(',', ':')).encode()
            assert raw == gzip.decompress((PREV/'observed.json.gz').read_bytes())
            report[layout] = dict(result=sha256(raw).hexdigest(), calls=sum(
                len(v) for data in result.values() for key, v in data.items() if key != 'version'),
                declarations={})
            for tag in ('node-6.34.0', 'node-7.47.0'):
                project = Path(temp)/layout/tag
                (project/'node_modules').mkdir(parents=True)
                (project/'node_modules/openai').symlink_to(sdk[tag])
                for stem in ('write_client', 'compact_client', 'stream_client'):
                    shutil.copyfile(folder/(stem+'.d.mts'), project/(stem+'.d.mts'))
                shutil.copyfile(PREV/'types.mts', project/'types.mts')
                subprocess.run(['node', compiler, '--strict', '--target', 'es2022', '--module',
                                'nodenext', '--noEmit', 'types.mts'], cwd=project, check=True, timeout=60)
                report[layout]['declarations'][tag] = 'pass'
            print(layout, report[layout], flush=True)
    (work/'sdk.json').write_text(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ('sdk', 'work', 'compiler'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args()
    base = args.work.resolve()
    assert base.is_relative_to(ROOT/'.q4t-work'/HERE.name)
    check(base, json.loads(args.sdk.read_bytes()), args.compiler.resolve(strict=True))
