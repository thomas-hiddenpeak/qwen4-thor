"""Recheck the ten-file package outside both application source trees."""
from hashlib import sha256
import io
import json
from pathlib import Path
import runpy
import sys
import tarfile
import tempfile


HERE = Path(__file__).resolve().parent
OLD = HERE.parent/'serve-followup-client-20261222'
FOLLOWUP = runpy.run_path(str(OLD/'verify.py'))
PINNED = runpy.run_path(str(HERE/'verify.py'))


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
        assert PINNED['collect'](sdk,package)==PINNED['check'](False)
        print('Package matched both previous routes and 360 multi-page project reads')


if __name__=='__main__':
    if len(sys.argv)!=3:
        raise SystemExit('Expected a qualified archive and the SDK path table under an exclusive lease')
    check(*map(Path,sys.argv[1:]))
