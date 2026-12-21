"""Check SDK downloads, response classification and TLS receipts."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
FILE = 'file_'+'a'*32
DATA = b'first\x00\xfftail'
SHA = sha256(DATA).hexdigest()


def cases():
    for read in (True,False):
        marker = 'read/' if read else 'verify/'
        media = {'Content-Type':'application/octet-stream'}
        length = {'Content-Length':str(len(DATA))}
        headers = dict(media,**length)
        def row(name,**extra):
            return dict(dict(name=marker+name, read=read, file=FILE, status=200, size=len(DATA),
                             digest=SHA, limit=len(DATA), headers=headers, interrupt=False,
                             chunks=[DATA[:6].hex(),DATA[6:].hex()]),**extra)
        yield row('ordinary')
        yield row('chunked',headers=media|{'Transfer-Encoding':'chunked'})
        yield row('unframed',headers=media)
        yield row('empty',headers=media|{'Content-Length':'0'},chunks=[],size=0,limit=0,
                  digest=sha256(b'').hexdigest())
        yield row('changed',chunks=[DATA[::-1].hex()])
        yield row('short',chunks=[DATA[:-1].hex()])
        yield row('long',headers=media,chunks=[DATA.hex(),'00'])
        yield row('wrong-digest',digest='0'*64)
        yield row('partial',status=206)
        yield row('range',headers=headers|{'Content-Range':'bytes 0-10/11'})
        yield row('wrong-media',headers=length|{'Content-Type':'application/json'})
        yield row('wrong-length',headers=media|{'Content-Length':'9'})
        yield row('dual',headers=headers|{'Transfer-Encoding':'chunked'})
        yield row('bad-length',headers=media|{'Content-Length':'1e1'})
        yield row('interrupted',interrupt=True)
        if read:
            yield row('over-budget',limit=len(DATA)-1)
        for status in (307,401,404,503):
            yield row(str(status),status=status)


def collect(sdk, source, mode):
    data = json.dumps(list(cases())).encode()
    def run(tag):
        cmd = ([sdk[tag],'-IB',HERE/'probe.py',source,mode] if tag.startswith('python-')
               else ['node',HERE/'probe.mjs',source,mode,sdk[tag]])
        return json.loads(subprocess.check_output(cmd,input=data,timeout=75))
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS,pool.map(run,TAGS)))
def expected(row, checked):
    label = row['name'].split('/')[-1]
    if checked and label=='over-budget':
        return ['stopped',[],0]
    sent = [['GET','/receipt/v1/files/'+FILE+'/content','0','identity']]
    if row['status']>=300:
        return [str(row['status']),sent,0]
    if row['interrupt']:
        outcome = 'lost'
    elif checked and label not in ('ordinary','chunked','unframed','empty'):
        outcome = 'rejected'
    else:
        outcome = sha256(bytes.fromhex(''.join(row['chunks']))).hexdigest()
    return [outcome,sent,1]


def check(data,checked):
    assert set(data)==set(TAGS)
    rows = list(cases())
    counts = Counter()
    for sdk,clients in data.items():
        modes = ['node'] if sdk.startswith('node-') else ['sync','async_']
        assert set(clients)=={'version',*modes} and clients['version']==sdk.split('-')[1]
        for mode in modes:
            assert len(clients[mode])==len(rows)==len({r['name'] for r in rows})==39
            for row in rows:
                observed = clients[mode][row['name']]
                assert observed==expected(row,checked), (sdk,mode,row['name'],observed)
                counts['received' if len(observed[0])==64 else observed[0]] += 1
    errors = {'307':20,'401':20,'404':20,'503':20,'lost':20}
    assert counts == errors | (dict(received=80,stopped=10,rejected=200) if checked else dict(received=290))
    print('checked' if checked else 'baseline',dict(counts))


def check_identity(source,prior):
    helpers = json.loads((HERE/'helpers.json').read_bytes())
    base = HERE.parent/'serve-upload-session-client-20261221'
    assert helpers['previous']==json.loads((base/'helpers.json').read_bytes())['current']
    assert helpers['previous'].keys()==helpers['current'].keys()
    for path,side in [(source,'current'),(prior,'previous')]:
        if path:
            for name,digest in helpers[side].items():
                assert sha256((path/name).read_bytes()).hexdigest()==digest, name
    sys.path.insert(0,str(ROOT))
    from tools.serve_audit import sdk_recovery_matrix as matrix
    table = matrix.build()
    assert table.encode()==(HERE/'sdk.csv').read_bytes()
    summary = matrix.summary(table)
    assert (summary['observations'],summary['with_observations'],summary['beta_observations'],
            summary['single_attempt_only'])==(4724,846,612,120)


if __name__=='__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('--sdk',type=Path)
    cli.add_argument('--source',type=Path,default=ROOT/'tools/serve_responses')
    cli.add_argument('--prior',type=Path)
    args = cli.parse_args()
    if not __debug__ or args.prior and not args.sdk:
        cli.error('Enable assertions. --prior requires --sdk')
    check_identity(args.source,args.prior)
    for checked,name,src,mode in [(False,'before',args.prior,'baseline'),(True,'after',args.source,'checked')]:
        data = json.loads(gzip.decompress((HERE/(name+'.json.gz')).read_bytes()))
        check(data,checked)
        if args.sdk and src:
            assert collect(json.loads(args.sdk.read_bytes()),src,mode)==data
    print('390 SDK pairs, 50 TLS GETs, 30 verified, 10 digest mismatches and 10 tenant refusals')
