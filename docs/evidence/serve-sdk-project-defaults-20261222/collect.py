"""Recollect with four Python SDKs under the project lease, using local HTTP transports."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
SOURCE=ROOT/'tools/serve_responses'
TAGS=['python-'+v for v in ('2.8.1','2.33.0','3.42.1','3.55.1')]
ROUTES=['recover','get','resume','cancel','stored','write','delete','eval']
MODES=['static','provider','absent','defaults','environment','transport','lost']


def collect(sdk,source=SOURCE,routes=ROUTES,modes=MODES):
    caps=runpy.run_path(str(HERE.parent/'serve-sdk-operation-headers-20261221/verify.py'))['CAPABILITIES']
    raw=json.dumps(dict(capabilities=caps,routes=routes,modes=modes)).encode()
    def run(tag):
        result=json.loads(subprocess.check_output([sdk[tag],'-IB',HERE/'probe.py',source],
                          cwd=source,input=raw,timeout=100))
        assert tag=='python-'+result.pop('version')
        return result
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS,pool.map(run,TAGS),strict=True))


if __name__=='__main__':
    result=collect(json.loads(Path(sys.argv[1]).read_bytes()),modes=MODES+['key','count','beta'])
    with Path(sys.argv[2]).open('xb') as out:
        out.write(gzip.compress(json.dumps(result,sort_keys=True,separators=(',',':')).encode(),mtime=0))
    for tag,group in result.items():
        print(tag,Counter(k.split('/')[-1] if trace and trace[0][7:]!=(
            [None]*4 if k.endswith('/absent') else ['one','original','first',None]) else v
            for table in group.values() for k,(v,trace) in table.items()))
