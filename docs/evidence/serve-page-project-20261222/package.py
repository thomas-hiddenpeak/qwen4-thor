"""Recheck the ten-file package outside both application source trees."""
from hashlib import sha256
import io
import json
from pathlib import Path
import runpy
import sys
import tarfile
import tempfile
from types import FunctionType

HERE = Path(__file__).resolve().parent
OLD = HERE.parent/'serve-followup-client-20261222'
FOLLOWUP = runpy.run_path(str(OLD/'verify.py'))
CONTAINER = runpy.run_path(str(HERE/'verify.py'))['CONTAINER']
FILES = runpy.run_path(str(HERE.parent/'serve-upload-client-snapshot-20261222'/'verify.py'))


def check(archive, settings):
    sdk = FOLLOWUP['sdk_paths'](json.loads(settings.read_bytes()))
    proof = json.loads((HERE/'readback.json').read_bytes())
    expected = json.loads((OLD/'observed.json').read_bytes())['routes']
    raw = archive.read_bytes()
    distro = FOLLOWUP['distro']
    assert set(proof['files']) == set(distro.FOLLOWUP_FILES)
    distro.verify_archive(io.BytesIO(raw),proof['final_archive_sha256'],proof['files'])
    with tempfile.TemporaryDirectory(dir=archive.resolve().parent) as tmp:
        package = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as members:
            for name,digest in proof['files'].items():
                path = package/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(members.extractfile(name).read())
                assert sha256(path.read_bytes()).hexdigest()==digest
        assert FOLLOWUP['compare'](package,sdk)['routes']==expected
        # Use the original drivers with only their child working directory changed.
        upload = FILES['UPLOAD']
        driver = upload['collect']
        collect = FunctionType(driver.__code__, dict(driver.__globals__,ROOT=package))
        assert collect(settings,False)==FILES['saved'](upload['HERE']/'after.json.gz')
        listing = CONTAINER['collect']
        collect = FunctionType(listing.__code__, dict(listing.__globals__, SOURCE=package/'tools/serve_responses'))
        rows = collect(sdk)
        CONTAINER['verify'](rows)
        assert rows==FILES['saved'](CONTAINER['HERE']/'observed.json.gz')
        print('Package matched both tool follow-up routes, 160 Upload reads and 882 container observations')


if __name__=='__main__':
    if len(sys.argv)!=3:
        raise SystemExit('Expected a qualified archive and the SDK path table under an exclusive lease')
    check(*map(Path,sys.argv[1:]))
