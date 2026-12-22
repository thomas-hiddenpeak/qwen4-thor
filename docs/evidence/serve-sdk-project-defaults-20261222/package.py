"""Run in an isolated directory, using only the files from the selected package."""
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import runpy
import sys
import tarfile
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT))
from tools.ci import client_handoff as distro

RUN=runpy.run_path(str(HERE/'collect.py'))
COMPARE=runpy.run_path(str(HERE/'regression.py'))['compare']


def verify(settings,folder,ten):
    sdk=json.loads(settings.read_bytes())
    saved=json.loads(gzip.decompress((HERE/'after.json.gz').read_bytes()))
    def run(src,routes):
        current=RUN['collect'](sdk,src,routes,RUN['MODES']+['key','count','beta'])
        total=0
        for tag in RUN['TAGS']:
            for mode in ('sync','async_'):
                expected={k:v for k,v in saved[tag][mode].items() if k.split('/')[0] in routes}
                assert current[tag][mode]==expected
                total+=len(expected)
        print(len(routes),'operations',total,'matches',flush=True)

    for entry,archive,files in [(HERE/'readback.json',distro.PACKAGE,distro.FILES),
                                 (ten,distro.FOLLOWUP_PACKAGE,distro.FOLLOWUP_FILES)]:
        proof=json.loads(entry.read_bytes())
        assert set(files)==set(proof['files'])
        raw=(folder/archive).read_bytes()
        distro.verify_archive(io.BytesIO(raw),proof['final_archive_sha256'],proof['files'])
        with tempfile.TemporaryDirectory(dir=folder.resolve()) as tmp:
            root=Path(tmp)
            with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as stream:
                for path,digest in proof['files'].items():
                    item=root/path
                    item.parent.mkdir(parents=True,exist_ok=True)
                    item.write_bytes(stream.extractfile(path).read())
                    assert sha256(item.read_bytes()).hexdigest()==digest
            if entry==ten:
                run(root/'tools/serve_responses',RUN['ROUTES'][:-1])
                assert COMPARE(sdk,root,'beta')==336
                assert COMPARE(sdk,root,'followup')==288
            else:
                run(root/'tools/serve_responses',RUN['ROUTES'][:5])
    with tempfile.TemporaryDirectory(dir=folder.resolve()) as tmp:
        file=Path(tmp)/'eval_client.py'
        file.write_bytes((RUN['SOURCE']/file.name).read_bytes())
        run(file.parent,['eval'])


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    verify(*map(Path,sys.argv[1:]))
