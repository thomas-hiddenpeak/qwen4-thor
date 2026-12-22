"""Bind the same Upload or Batch operation throughout a multi-request check."""
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
UPLOAD = runpy.run_path(str(HERE.parent/'serve-upload-completion-20261221'/'verify.py'))
BATCH = runpy.run_path(str(HERE.parent/'serve-batch-download-20261221'/'verify.py'))
VERSIONS = UPLOAD['VERSIONS']
SOURCE = HERE.parent/'serve-batch-business-20261111'


def fixture():
    data = UPLOAD['fixture']()
    job = json.loads((SOURCE/'chat-poll-6.wire').read_bytes())
    source = (SOURCE/'chat-input.jsonl').read_bytes()
    files, digests = [], {}
    for lane,suffix in (('output','_output.jsonl'), ('error','_errors.jsonl')):
        raw = (SOURCE/('chat-'+lane+'.wire')).read_bytes()
        file = dict(id=job[lane+'_file_id'],bytes=len(raw),object='file',status='processed',
                    created_at=job['completed_at'],expires_at=job['completed_at']+2592000,
                    purpose='batch_output',filename=job['id']+suffix)
        files.append(dict(file=file,data=b64encode(raw).decode()))
        digests[file['id']] = sha256(raw).hexdigest()
    cases = ['control','key','base','header','owner','all','dynamic']
    return dict(data,job=job,input=b64encode(source).decode(),input_sha256=sha256(source).hexdigest(),
                batch_request={k:job[k] for k in ('input_file_id','endpoint','completion_window')},
                files=files,digests=digests,max_bytes=sum(x['file']['bytes'] for x in files),
                cases=cases+['batch-'+case for case in cases+['first','second']])


ENV = ['env','batch-env','batch-env-last']


def collect(sdk,environment=False):
    assert set(sdk)==set(VERSIONS)
    data=fixture()
    if environment:
        data['cases']=ENV
    payload=json.dumps(data).encode()
    def run(name):
        cmd=([sdk[name],'-IB',HERE/'probe.py'] if name.startswith('python-')
             else ['node',HERE/'probe.mjs',sdk[name]])
        return json.loads(subprocess.check_output(cmd,cwd=ROOT,input=payload,timeout=60))
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(VERSIONS,pool.map(run,VERSIONS),strict=True))



def expected(batch, fault, before):
    data = fixture()
    if batch:
        paths = ['/files/'+item['file']['id'] for item in data['files']]
        targets = ['/batches/'+data['job']['id'], *paths, *(p+'/content' for p in paths)]
    else:
        targets = ['/uploads', '/files/'+data['original']['file']['id']+'/content']
    trace = []
    for i, path in enumerate(targets):
        # Batch used to share a view only for metadata. The default header
        # mapping was still shared with the application throughout the call.
        switched = before and i >= (4 if fault=='second' else 1)
        other = switched and (not batch or i>=3)
        combined = fault in ('first','second','all')
        moved = other and (combined or fault in ('base','dynamic'))
        owner = other and (combined or fault=='owner')
        write = path=='/uploads'
        trace.append([
            'POST' if write else 'GET', 'other.invalid' if moved else 'fixture.invalid',
            ('/next/v1' if moved else '/record/v1')+path,
            not (other and (combined or fault=='key')),
            'next' if switched and (combined or fault=='header') else 'original',
            'receipt' if write else None,
            dict(data['request'],q4t_replay_only=True) if write else None,
            'next' if owner else 'one','next' if owner else 'original',
            'next' if switched and fault=='transport' else None,
        ])
    if not before and fault=='transport':
        return ['stopped',trace[:1]]
    return ['ok',trace]


def saved(file):
    return json.loads(gzip.decompress(file.read_bytes()))


def check_environment():
    # The first candidate failed to isolate SDK constructor defaults.
    for before in (True,False):
        history=saved(HERE/('environment-before.json.gz' if before else 'environment-after.json.gz'))
        assert set(history)==set(VERSIONS)
        for tag,results in history.items():
            python=tag.startswith('python-')
            modes=['sync','async_'] if python else ['node']
            assert set(results)=={'version',*modes} and results['version']==tag.split('-')[1]
            for mode in modes:
                cases=ENV+(['transport','batch-transport'] if python else [])
                assert set(results[mode])==set(cases)
                for case,row in results[mode].items():
                    batch=case.startswith('batch-')
                    target=expected(batch,case.removeprefix('batch-'),False)
                    if case in ENV:
                        first=4 if case.endswith('last') else 3 if batch else 1
                        for i,request in enumerate(target[1]):
                            request[7:]=[None]*3
                            if before and i>=first:
                                if python:
                                    request[7:9]=['next','next']
                                if tag.startswith(('python-3','node-7')):
                                    request[9]='next'
                    assert row==target, (tag,mode,case)
    print('30 environment changes paired, 27 former drifts, 16 repeated shared transport stops')


def check():
    check_environment()
    data=fixture()
    for before, count in ((True,646),(False,606)):
        history=saved(HERE/('before.json.gz' if before else 'after.json.gz'))
        assert set(history)==set(VERSIONS)
        rows=requests=0
        for tag,results in history.items():
            python=tag.startswith('python-')
            modes=['sync','async_'] if python else ['node']
            assert set(results)=={'version',*modes} and results['version']==tag.split('-')[1]
            for mode in modes:
                cases=data['cases']+(['transport','batch-transport'] if python else [])
                assert set(results[mode])==set(cases)
                for case,row in results[mode].items():
                    assert row==expected(case.startswith('batch-'),case.removeprefix('batch-'),before), (tag,mode,case)
                    rows+=1
                    requests+=len(row[1])
        assert rows==176 and requests==count
    print('176 paired cases, 646 original and 606 current in-memory requests')


def replay(settings):
    sdk=json.loads(settings.read_bytes())
    assert collect(sdk)==saved(HERE/'after.json.gz')
    assert collect(sdk,True)==saved(HERE/'environment-after.json.gz')
    def verify_previous(old,file):
        assert old['collect'](settings)==saved(old['HERE']/file)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(verify_previous,[UPLOAD,BATCH],['after.json.gz','results.json.gz']))
    print('160 Upload and 140 Batch results unchanged')


if __name__=='__main__':
    check()
    if len(sys.argv)==2:
        replay(Path(sys.argv[1]))
    elif len(sys.argv)!=1:
        raise SystemExit('Optionally pass the SDK path table under an exclusive lease')
