"""Compare SDK requests in memory. Pass a local SDK map, reader directory and new gzip path."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REF = runpy.run_path(str(HERE.parent/'serve-sdk-operation-headers-20261221/verify.py'))
ROWS = [[op,beta,multi] for op in ('delete','get','recover','cancel','resume')
        for beta in (False,True) for multi in (False,True)]
ROWS.extend([[name,False,False] for name in ('eval','stored','files')])
DATA = dict(rows=ROWS,include=['file_search_call.results','web_search_call.action.sources'],
                       capabilities=REF['CAPABILITIES'])


def collect(dirs, source, review=False):
    def run(tag):
        cmd = ([dirs[tag],'-IB',HERE/'probe.py',source] if tag.startswith('python-')
               else ['node',HERE/'probe.mjs',source,dirs[tag]])
        return json.loads(subprocess.check_output(cmd,input=json.dumps(dict(DATA,review=review)).encode(),timeout=100))
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(REF['TAGS'],pool.map(run,REF['TAGS'])))


if __name__=='__main__':
    result = collect(json.loads(Path(sys.argv[1]).read_bytes()),sys.argv[2],sys.argv[4:]==['--review'])
    with Path(sys.argv[3]).open('xb') as f:
        f.write(gzip.compress(json.dumps(result,sort_keys=True).encode(),mtime=0))
