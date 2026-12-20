"""Direct SDK and keyed recovery controls. The server is replaced by an in-memory transport."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = ROOT/'tools/serve_responses'
TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
COMMON = dict(header='Idempotency-Key',lookup_field='q4t_replay_only',lookup_value=True,
              missing_receipt='stored_write_outcome_unknown')
MATCH = dict(COMMON,match='same_client_key_target_and_body')
CAPABILITIES = dict(
    responses=dict(creation_receipt=dict(COMMON,requires_store=True,recovery='retrieve_original_resource_or_stream')),
    application_state=dict(stored_write_receipts=dict(MATCH,post_paths=['/v1/conversations','/v1/chat/completions/{completion_id}'])),
    batches=dict(endpoint='/v1/batches',creation_receipt=dict(MATCH,retention_seconds=86400,replay='current_resource')),
    uploads=dict(endpoint='/v1/uploads',profile='q4t-uploads-v1',create=True,
        creation_receipt=dict(header='Idempotency-Key',retention_seconds=86400,lookup_query='q4t_replay_only=true',
            operations=['create','parts'],replay='current_upload_or_pending_part',missing_receipt=COMMON['missing_receipt'])),
    evals=dict(write_receipts=dict(MATCH,post_paths=['/v1/evals'],replay='current_resource')))
TARGETS = {
    'create':('/responses',dict(input='Q')),
    'create-beta':('/responses?beta=true',dict(input='Q')),
    'anonymous':('/responses',dict(input='Q')),
    'delete':('/responses/resp_a?beta=true',None),
    'chat':('/chat/completions',dict(messages=[])),
    'recover':('/responses',dict(input='Q')),
    'recover-beta':('/responses?beta=true',dict(input='Q')),
    'cancel':('/responses/resp_a/cancel',dict(background=True,input='Q')),
    'cancel-beta':('/responses/resp_a/cancel?beta=true',dict(background=True,input='Q')),
    'stored':('/conversations',{}),
    'update':('/chat/completions/user_id',dict(metadata={})),
    'batch':('/batches',dict(input_file_id='file_a',endpoint='/v1/responses',completion_window='24h')),
    'upload':('/uploads',dict(filename='doc.txt',purpose='user_data',bytes=8,mime_type='text/plain')),
    'eval':('/evals',{}),
}


def cases():
    for action,(target,body) in TARGETS.items():
        for lost in (False, True):
            yield dict(name=action+('-lost' if lost else '-404'),action=action,target=target,body=body,
                       lost=lost,beta=action.endswith('-beta'),
                       write=action in ('create','create-beta','anonymous','chat','delete'),
                       keyed=action not in ('anonymous','delete','cancel','cancel-beta'))


def collect(dirs, source):
    data = json.dumps(dict(rows=list(cases()),capabilities=CAPABILITIES)).encode()
    def run(tag):
        cmd = ([dirs[tag],'-IB',HERE/'probe.py',source] if tag.startswith('python-')
               else ['node',HERE/'probe.mjs',source,dirs[tag]])
        return json.loads(subprocess.check_output(cmd,input=data,timeout=65))
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS,pool.map(run,TAGS)))


def check(before, after):
    assert set(before)==set(after)==set(TAGS)
    counts = Counter()
    for tag in TAGS:
        old, new = before[tag], after[tag]
        py = tag.startswith('python-')
        assert old['version']==new['version']==tag.split('-')[1]
        views = ['sync','async_'] if py else ['node']
        assert set(old)==set(new)==set(views+['version'])
        modes = ['clean','sdk-key','sdk-count']+(['transport-key','transport-count'] if py else
                                                   ['headers-key','array-count'])
        for view in views:
            expected = {m+'/'+r['name'] for r in cases() for m in modes}
            assert set(old[view])==set(new[view])==expected
            for row in cases():
                action = row['action']
                method = 'DELETE' if action=='delete' else 'POST'
                keys = ['chosen'] if row['keyed'] else []
                replay = True if not row['write'] and row['keyed'] else None
                path = '/gateway/v1'+row['target']
                for mode in modes:
                    name = mode+'/'+row['name']
                    prior, current = old[view][name], new[view][name]
                    original_keys, tries = keys, ['0']
                    if mode=='clean':
                        counts['keyed' if keys else 'bare'] += 1
                        assert prior==current
                    else:
                        assert current==[], (tag,view,name,current)
                        if mode.endswith('-key') and not keys:
                            original_keys = ['global']
                            counts['inherited'] += 1
                        elif mode=='sdk-key' and tag.startswith('python-2.'):
                            original_keys = ['global','chosen']
                            counts['duplicate'] += 1
                        elif not py and mode.endswith('-count'):
                            tries = ['7']
                            counts['retry'] += 1
                        else:
                            counts['shadowed'] += 1
                    assert prior==[[method,path,original_keys,tries,replay]], (tag,view,name,prior)
    assert counts==dict(bare=80,keyed=200,inherited=160,duplicate=80,retry=112,shadowed=768)
    print(sum(counts.values()),'pairs',dict(counts))


def check_chat(source, prior, sdk):
    fixture = ROOT/'docs/evidence/serve-preflight-20261103/execution-final/business/candidate-mtp/capabilities.json'
    archived = json.loads((HERE/'chat.json').read_bytes())
    assert set(archived)=={'old','new'}
    for side,directory in [('old',prior),('new',source)]:
        if sdk and directory:
            cmd = ['node',HERE/'chat.mjs',directory.parent/'examples/js',sdk,fixture]
            assert json.loads(subprocess.check_output(cmd,timeout=30))==archived[side]
        assert set(archived[side])==set(TAGS[-2:])
        for tag, rows in archived[side].items():
            affected = tag.startswith('node-7.')
            expected = {}
            for mode in ('clean','key','count'):
                for action in ('chat','createStoredCompletion','recoverStoredCompletion'):
                    for stream in (False,True):
                        name = '/'.join((mode,action,str(stream).lower()))
                        blocked = affected and side=='new' and mode!='clean'
                        key = 'chosen' if action!='chat' else ('global' if affected and mode=='key' else None)
                        count = '7' if affected and mode=='count' else '0'
                        lookup = True if action=='recoverStoredCompletion' else None
                        expected[name] = [] if blocked else [[key,count,lookup,stream]]
            assert expected==rows, (side,tag)
    print('36 Chat SDK pairs, 12 inherited configurations stopped')


def check_late(source, sdk):
    data = json.loads((HERE/'late.json').read_bytes())
    assert set(data)=={'initial','fixed'}
    for phase, observed in data.items():
        assert set(observed)==set(TAGS)
        for tag, item in observed.items():
            assert item['version']==tag.split('-')[1]
            expected = {}
            if tag.startswith('node-'):
                for mode in ('pre','clean','late'):
                    for action in ('anonymous','keyed','recover','recover-beta','cancel','cancel-beta','eval','stored'):
                        key = None if action=='anonymous' or action.startswith('cancel') else 'chosen'
                        values = [['global','7']] if mode=='late' and phase=='initial' else [[key,'0']]
                        expected[mode+'/'+action] = [] if mode=='pre' else values
            else:
                for mode in ('clean','count','key'):
                    for beta in (False,True):
                        for asynchronous in (False,True):
                            stop = phase=='fixed' and mode!='clean' and tag.startswith('python-3.')
                            expected[f'{mode}/{beta}/{asynchronous}'] = 'stopped' if stop else 'allowed'
            assert item['results']==expected, (phase,tag)
    if sdk:
        dirs = json.loads(sdk.read_bytes())
        def run(tag):
            cmd = ([dirs[tag],'-IB',HERE/'late.py'] if tag.startswith('python-') else
                   ['node',HERE/'late.mjs',source,dirs[tag]])
            result = subprocess.check_output(cmd,cwd=ROOT,input=json.dumps(CAPABILITIES).encode(),timeout=45)
            assert json.loads(result)==data['fixed'][tag], tag
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(run,TAGS))
    print('96 review controls, 16 late Fetch overrides and 16 environment conflicts fixed')


def check_sources(source, prior):
    helpers = json.loads((HERE/'helpers.json').read_bytes())
    assert helpers['previous']=={k:v for k,v in json.loads(
        (HERE.parent/'serve-response-selector-headers-20261221/helpers.json').read_bytes()
    )['current'].items() if 'write_client.' in k}
    for filename, previous, stem in (
        ('readback.json','serve-response-selector-headers-20261221','stream_client'),
        ('eval-readback.json','serve-eval-wire-20261220','eval_client'),
    ):
        proof = json.loads((HERE/filename).read_bytes())
        old = json.loads((HERE.parent/previous/'readback.json').read_bytes())
        assert proof['previous_archive_sha256']==old['final_archive_sha256']
        assert proof['files'].keys()==old['files'].keys()
        assert set(proof['changed'])=={k for k,v in old['files'].items() if proof['files'][k]!=v}=={
            'tools/serve_responses/'+stem+'.'+ext for ext in ('py','mjs')} | (
                {'tools/examples/js/chat_client.mjs'} if stem=='stream_client' else set())
        for directory, files in [(source,proof['files']|helpers['current']),(prior,old['files']|helpers['previous'])]:
            if directory is None:
                continue
            for name,digest in files.items():
                if name.startswith('tools/') and (directory!=source or source!=SOURCE):
                    assert sha256((directory.parents[1]/name).read_bytes()).hexdigest()==digest, name
                if directory==source:
                    assert sha256((ROOT/name).read_bytes()).hexdigest()==digest, name


if __name__=='__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('--sdk', type=Path)
    cli.add_argument('--source', type=Path, default=SOURCE)
    cli.add_argument('--output', type=Path)
    cli.add_argument('--prior', type=Path)
    args = cli.parse_args()
    if (args.output or args.prior) and not args.sdk:
        cli.error('Specify the SDK paths with --sdk')
    if args.output:
        data = collect(json.loads(args.sdk.read_bytes()),args.source)
        with args.output.open('xb') as out:
            out.write(gzip.compress(json.dumps(data,separators=(',',':')).encode(),mtime=0))
    else:
        check_sources(args.source,args.prior)
        check_late(args.source,args.sdk)
        check_chat(args.source,args.prior,args.sdk)
        before,after = (json.loads(gzip.decompress((HERE/(side+'.json.gz')).read_bytes()))
                        for side in ('before','after'))
        check(before,after)
        if args.sdk:
            sdk = json.loads(args.sdk.read_bytes())
            assert collect(sdk,args.source)==after
            if args.prior:
                assert collect(sdk,args.prior)==before
            print('SDK replay matches the recorded requests')
