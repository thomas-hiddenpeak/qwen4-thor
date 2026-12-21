"""Compare the SDK example and checked file and part helpers with in-memory transports."""
import argparse
import base64
import sys
import runpy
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
CAPS = dict(files=dict(profile='q4t-files-v1',create=True,multipart=True,endpoint='/v1/files',max_file_bytes=512<<20,
    creation_receipt=dict(BASE,match='same_client_key_metadata_and_file_bytes')),
    uploads=dict(profile='q4t-uploads-v1',endpoint='/v1/uploads',create=True,parts=True,max_part_bytes=64<<20,
    creation_receipt=dict(BASE,operations=['create','parts'],replay='current_upload_or_pending_part')))
UPLOAD = 'upload_'+'a'*32
FILE = 'file_'+'b'*32
PART = 'part_'+'c'*32


def cases():
    for kind in ('file','part'):
        file = kind=='file'
        target = 'files' if file else 'uploads'
        payload = b'four\x00two\n\xff\x80'
        source = dict(filename='answer.txt',mime_type='text/plain',purpose='user_data')
        valid = (dict(id=FILE,object='file',created_at=1700000000,status='processed',
                      filename=source['filename'],purpose='user_data',bytes=len(payload)) if file else
                 dict(id=PART,object='upload.part',created_at=1700000001,upload_id=UPLOAD))
        for lookup in (False,True):
            def row(label,reply=valid,**opts):
                spec = dict(name=kind+('/lookup/' if lookup else '/first/')+label,kind=kind,lookup=lookup,
                            known=valid['id'] if lookup else None,source=source,upload=UPLOAD,
                            key='example-'+kind,hex=payload.hex(),caps=CAPS,media='application/json',
                            preset=False,status=200,wire=json.dumps(reply,separators=(',',':')))
                spec.update(opts)
                return spec
            yield row('ordinary')
            yield row('empty',dict(valid,bytes=0) if file else valid,hex='')
            if lookup:
                yield row('unknown-id',known=None)
                yield row('wrong-id',known=kind+'_'+'e'*32)
            if file:
                for purpose,ttl in [('batch',2592000),('user_data',3600)]:
                    spec = dict(source,filename='测试.jsonl',purpose=purpose)
                    if purpose!='batch':
                        spec['expires_after']=dict(anchor='created_at',seconds=ttl)
                    reply = dict(valid,filename=spec['filename'],purpose=purpose,expires_at=valid['created_at']+ttl)
                    yield row(purpose,reply,source=spec)
                    yield row('drift-'+purpose,dict(reply,expires_at=reply['expires_at']+1),source=spec)
                for k,v in dict(filename='other.txt',purpose='evals',bytes=len(payload)+1,status='pending',
                                expires_at=None).items():
                    yield row('wrong-'+k,dict(valid,**{k:v}))
            else:
                yield row('other-parent',dict(valid,upload_id='upload_'+'d'*32))
            yield row('no-receipt',caps={target:{k:v for k,v in CAPS[target].items() if k!='creation_receipt'}})
            yield row('wrong-selector',caps={target:dict(CAPS[target],creation_receipt=dict(
                CAPS[target]['creation_receipt'],lookup_query='q4t_replay_only=false'))})
            yield row('preset',preset=True)
            yield row('bad-id',dict(valid,id='incorrect'))
            yield row('extra',dict(valid,other='unverified'))
            yield row('missing',{})
            yield row('mistyped',dict(valid,object='list'))
            yield row('boolean',dict(valid,created_at=True))
            yield row('fraction',wire=json.dumps(valid).replace(str(valid['created_at']),
                                                            str(valid['created_at'])+'.00000000001'))
            yield row('duplicate',wire='{"id":"wrong",'+json.dumps(valid)[1:])
            yield row('partial',status=206)
            yield row('media',media='text/plain')
            for status in [0,307,409,504]:
                yield row('error-'+str(status),dict(error={'message':'fixture'}),status=status)


def collect(sdk, source, mode):
    data = json.dumps(dict(rows=list(cases()))).encode()
    def run(tag):
        cmd = ([sdk[tag],'-IB',HERE/'probe.py',source,mode] if tag.startswith('python-')
               else ['node',HERE/'probe.mjs',source,mode,sdk[tag]])
        return json.loads(subprocess.check_output(cmd,input=data,timeout=75))
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS,pool.map(run,TAGS)))


def expected(row, checked):
    label = row['name'].split('/')[-1]
    if row['preset'] or checked and label in ('no-receipt', 'wrong-selector'):
        return ['stopped', []]
    payload = bytes.fromhex(row['hex'])
    data = [len(payload), sha256(payload).hexdigest()]
    path = '/receipt/v1/'
    if row['kind'] == 'part':
        path += 'uploads/'+UPLOAD+'/parts'
        fields = [['data', data]]
    else:
        path += 'files'
        spec = row['source']
        fields = [['file', data+[spec['filename'], spec['mime_type']]], ['purpose', spec['purpose']]]
        fields += [['expires_after['+k+']', str(v)] for k,v in spec.get('expires_after', {}).items()]
    if row['lookup']:
        path += '?q4t_replay_only=true'
    result = 'returned'
    if row['status'] in (0,307,409,504):
        result = str(row['status'] or 'lost')
    elif checked and label not in ('ordinary','unknown-id','empty','batch','user_data'):
        result = 'rejected'
    return [result, [['POST', path, [row['key']], ['0'], sorted(fields)]]]


def check(data, checked):
    assert set(data) == set(TAGS)
    rows = list(cases())
    counts = Counter()
    for sdk, clients in data.items():
        modes = ['node'] if sdk.startswith('node-') else ['sync','async_']
        assert set(clients) == {'version', *modes} and clients['version'] == sdk.split('-')[1]
        for mode in modes:
            assert len(clients[mode]) == len(rows) == len({r['name'] for r in rows}) == 96
            for row in rows:
                observed = clients[mode][row['name']]
                assert observed == expected(row,checked), (sdk,mode,row['name'],observed)
                counts[observed[0]] += 1
    errors = {'307':40, '409':40, '504':40, 'lost':40}
    assert counts == errors | (dict(returned=140, stopped=120, rejected=540) if checked
                                else dict(returned=760, stopped=40))
    print('checked' if checked else 'baseline', dict(counts))


def check_identity(source, prior):
    helpers = json.loads((HERE/'helpers.json').read_bytes())
    base = HERE.parent/'serve-sdk-operation-headers-20261221'
    old = json.loads((base/'helpers.json').read_bytes())['current']
    assert helpers['previous'] == {Path(k).name:v for k,v in old.items()}
    assert helpers['current'].keys() == helpers['previous'].keys()
    for path, side in [(source,'current'),(prior,'previous')]:
        if path:
            for name,digest in helpers[side].items():
                assert sha256((path/name).read_bytes()).hexdigest() == digest, name
    raw = HERE.parent/'serve-file-recovery-20261217/observation.json.gz'
    caps = json.loads(base64.b64decode(json.loads(gzip.decompress(raw.read_bytes()))['base64']['capabilities.wire']))
    for group, fields in CAPS.items():
        assert {name:caps[group][name] for name in fields} == fields
    sys.path.insert(0,str(ROOT))
    from tools.serve_audit import sdk_recovery_matrix as matrix
    assert matrix.build().encode() == (HERE/'sdk.csv').read_bytes()


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--sdk',type=Path)
    cli.add_argument('--source',type=Path,default=ROOT/'tools/serve_responses')
    cli.add_argument('--prior',type=Path)
    cli.add_argument('--output',type=Path)
    cli.add_argument('--mode',choices=('baseline','checked'),default='checked')
    args=cli.parse_args()
    if not __debug__:
        cli.error('Assertions must be enabled')
    if (args.prior or args.output) and not args.sdk:
        cli.error('Specify --sdk for capture or replay')
    if args.output:
        data=collect(json.loads(args.sdk.read_bytes()),args.source,args.mode)
        with args.output.open('xb') as dst:
            dst.write(gzip.compress(json.dumps(data,separators=(',',':')).encode(),mtime=0))
    else:
        check_identity(args.source,args.prior)
        names = runpy.run_path(str(HERE/'names.py'))
        names['check']()
        if args.sdk:
            assert names['collect'](json.loads(args.sdk.read_bytes()),args.source) == json.loads(
                (HERE/'names.json').read_bytes())['fixed']
        for checked,name,src,mode in [(False,'before',args.prior,'baseline'),(True,'after',args.source,'checked')]:
            data = json.loads(gzip.decompress((HERE/(name+'.json.gz')).read_bytes()))
            check(data,checked)
            if args.sdk and src:
                assert collect(json.loads(args.sdk.read_bytes()),src,mode) == data
        print('960 SDK pairs, 60 TLS attempts checked')
