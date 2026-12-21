"""Compare Upload clients on generated SDK requests and captured TLS exchanges."""
import argparse
import csv
import io
import sys
import base64
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
BASE = dict(header='Idempotency-Key',lookup_query='q4t_replay_only=true',retention_seconds=86400,
            missing_receipt='stored_write_outcome_unknown')
CAPS = dict(uploads=dict(max_bytes=8<<30,expires_seconds=3600,profile='q4t-uploads-v1',endpoint='/v1/uploads',create=True,parts=True,max_part_bytes=64<<20,
    creation_receipt=dict(BASE,operations=['create','parts'],replay='current_upload_or_pending_part')))
UPLOAD = 'upload_'+'a'*32
FILE = 'file_'+'b'*32


def cases():
    source = dict(bytes=11,filename='资料.txt',mime_type='text/plain',purpose='user_data',
                  expires_after=dict(anchor='created_at',seconds=3600))
    valid = dict(id=UPLOAD,object='upload',created_at=1700000000,expires_at=1700003600,
                 status='pending',filename=source['filename'],purpose='user_data',bytes=source['bytes'])

    def row(name,reply=valid,*,lookup=False,**changes):
        opts=dict(name=name,lookup=lookup,source=source,key='begin',known=UPLOAD,
                  caps=CAPS,media='application/json',status=200,preset=False,wire=json.dumps(reply))
        return dict(opts,**changes)

    yield row('normal')
    yield row('zero',dict(valid,bytes=0),source=dict(source,bytes=0))
    yield row('limit',dict(valid,bytes=8<<30),source=dict(source,bytes=8<<30))
    batch = dict(source,purpose='batch',filename='input.jsonl')
    del batch['expires_after']
    yield row('batch',dict(valid,filename='input.jsonl',purpose='batch'),source=batch)
    yield row('no-receipt',caps={})
    yield row('over-limit',caps=dict(uploads=dict(CAPS['uploads'],max_bytes=10)))
    yield row('preset',preset=True)
    yield row('partial',status=206)
    yield row('media',media='text/plain')
    yield row('fraction',wire=json.dumps(valid).replace('"bytes": 11','"bytes": 11.00000000000000001'))
    yield row('duplicate',wire='{"filename":"other",'+json.dumps(valid)[1:])
    for k,v in dict(filename='other.txt',purpose='batch',bytes=10,id=FILE,expires_at=1700003601,
                    object='file',file=None,other=True).items():
        yield row('wrong-'+k,dict(valid,**{k:v}))
    for status in ('cancelled','expired'):
        yield row(status,dict(valid,status=status))
        yield row('lookup-'+status,dict(valid,status=status),lookup=True)
    for offset in [-1,0,1]:
        created = valid['expires_at']+offset
        file = dict(id=FILE,object='file',status='processed',filename=source['filename'],purpose='user_data',
                    bytes=source['bytes'],created_at=created,expires_at=created+3600)
        result = dict(valid,status='completed',file=file)
        if offset==-1:
            yield row('completed',result)
        yield row('file-at-'+str(offset),result,lookup=True)
    for status in (0,307,401,409,504):
        yield row('error-'+str(status),dict(error=dict(message='fixture')),status=status)


def collect(sdk, source, mode):
    data = json.dumps(dict(rows=list(cases()))).encode()
    def run(tag):
        cmd = ([sdk[tag],'-IB',HERE/'probe.py',source,mode] if tag.startswith('python-')
               else ['node',HERE/'probe.mjs',source,mode,sdk[tag]])
        return json.loads(subprocess.check_output(cmd,input=data,timeout=75))
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS,pool.map(run,TAGS)))
def expected(row, checked):
    name = row['name']
    if row['preset'] or checked and name in ('no-receipt','over-limit'):
        return ['stopped',[]]
    body = dict(row['source'])
    if row['lookup']:
        body['q4t_replay_only'] = True
    sent = [['POST','/receipt/v1/uploads',[row['key']],['0'],body]]
    if row['status'] in (0,307,401,409,504):
        return [str(row['status'] or 'lost'),sent]
    valid = ('normal','zero','limit','batch','lookup-cancelled','lookup-expired','file-at--1')
    return ['returned' if not checked or name in valid else 'rejected',sent]


def check(data, checked):
    assert set(data)==set(TAGS)
    rows = list(cases())
    counts = Counter()
    for sdk,clients in data.items():
        modes = ['node'] if sdk.startswith('node-') else ['sync','async_']
        assert set(clients)=={'version',*modes} and clients['version']==sdk.split('-')[1]
        for mode in modes:
            assert len(clients[mode])==len(rows)==len({r['name'] for r in rows})==32
            for row in rows:
                observed = clients[mode][row['name']]
                assert json.dumps(observed,sort_keys=True)==json.dumps(expected(row,checked),sort_keys=True), (
                    sdk,mode,row['name'],observed)
                counts[observed[0]] += 1
    errors = {'307':10,'401':10,'409':10,'504':10,'lost':10}
    assert counts == errors | (dict(returned=70,stopped=30,rejected=170) if checked
                                else dict(returned=260,stopped=10))
    print('checked' if checked else 'baseline',dict(counts))


def check_identity(source,prior):
    helpers = json.loads((HERE/'helpers.json').read_bytes())
    base = HERE.parent/'serve-multipart-receipt-helpers-20261221'
    assert helpers['previous']==json.loads((base/'helpers.json').read_bytes())['current']
    assert helpers['previous'].keys()==helpers['current'].keys()
    for path,side in [(source,'current'),(prior,'previous')]:
        if path:
            for name,digest in helpers[side].items():
                assert sha256((path/name).read_bytes()).hexdigest()==digest, name
    raw = HERE.parent/'serve-file-recovery-20261217/observation.json.gz'
    caps = json.loads(base64.b64decode(json.loads(gzip.decompress(raw.read_bytes()))['base64']['capabilities.wire']))
    assert {name:caps['uploads'][name] for name in CAPS['uploads']}==CAPS['uploads']
    sys.path.insert(0,str(ROOT))
    from tools.serve_audit import single_attempt_guide as guide
    rows = guide.build()
    stream = io.StringIO()
    writer = csv.DictWriter(stream,fieldnames=list(rows[0]),lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    assert stream.getvalue().encode()==(HERE/'guide.csv').read_bytes()
    old = (HERE.parent/'serve-vector-search-direct-20261221/guide.csv').read_text()
    columns = {'observations','sources','evidence','outcomes','observed_access'}
    changed = []
    for before,after in zip(csv.DictReader(io.StringIO(old)),csv.DictReader(io.StringIO(stream.getvalue())),strict=True):
        if before != after:
            assert before['target'] in (guide.UPLOAD+'complete',guide.UPLOAD+'cancel')
            assert {k for k in before if before[k]!=after[k]}<=columns
            changed.append((before['sdk'],before['target']))
    assert len(set(changed))==12 and sum(int(r['observations']) for r in rows)==560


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
    print('320 SDK pairs, 100 TLS SDK calls, 10 ordered downloads and 10 other-client controls')
