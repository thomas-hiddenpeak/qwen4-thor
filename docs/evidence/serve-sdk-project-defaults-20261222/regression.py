"""Compare actual SDK operations with saved outcomes, including success, rejection and cursor safety."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
CHAT=HERE.parent/'serve-chat-history-project-20261222'
BETA=HERE.parent/'serve-sdk-beta-recovery-20261219'
FOLLOWUP=HERE.parent/'serve-followup-project-20261222'
PAGES=HERE.parent/'serve-page-project-20261222'


def read(path):
    with gzip.open(path) as raw:
        return json.load(raw)


def compare(settings,root,kind):
    version=[v for v in settings if v.startswith('python-')]
    assert len(version)==4
    if kind=='beta':
        directory=BETA
        cases=runpy.run_path(str(directory/'cases.py'))['fixtures']()
        expected=read(directory/'results.json.gz')['new']
        args=[directory/'python_probe.py',root,'after']
    else:
        directory=FOLLOWUP if kind=='followup' else PAGES
        cases=runpy.run_path(str(directory/'verify.py'))['sample']()
        expected=read(directory/'after.json.gz')
        args=[directory/'client.py']
        if kind=='followup':
            args.append(root)
    payload=json.dumps(cases,ensure_ascii=False).encode()
    def run(tag):
        result=json.loads(subprocess.check_output([settings[tag],'-IB',*args],cwd=root,
                                                   input=payload,timeout=75))
        assert result==expected[tag],(kind,tag)
        return sum(len(result[mode]) for mode in ('sync','async_'))
    with ThreadPoolExecutor(max_workers=3) as pool:
        n=sum(pool.map(run,version))
    print(kind,n,flush=True)
    return n


if __name__=='__main__':
    sdk=json.loads(Path(sys.argv[1]).read_bytes())
    for kind in ('beta','followup','pages'):
        compare(sdk,ROOT,kind)
    chat=runpy.run_path(str(CHAT/'verify.py'))
    assert chat['python_sdk'](sdk,sys.argv[2])==read(CHAT/'sdk-after.json.gz')
    print('chat 184')
