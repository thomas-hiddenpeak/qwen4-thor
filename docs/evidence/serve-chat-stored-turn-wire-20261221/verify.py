"""Verify the frozen L1 evidence or repeat it with the original SDKs, no listener."""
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
sys.path.insert(0, str(HERE))
from cases import fixtures

PRIOR = HERE.parent/'serve-mcp-mixed-resume-20261221'
SDK = Path('tools/serve_chat_storage/python_client.py')
TAGS = ('python', 'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0')


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()) if path.suffix=='.gz' else path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def versions():
    return {'old':read(PRIOR/'readback.json'), 'new':read(HERE/'readback.json')}


def native(work, cases):
    cases = {k:r for k,r in cases.items() if 'messages' in r['request']}
    # This old trace omits its cancellation credential. Keep its refusal
    # and use a fixture-only value for a separate offline parser control.
    redacted = cases['pinned-wrong-input']['request']
    assert 'cancel_token' not in redacted
    cases['parser-token-control'] = dict(request=dict(redacted,cancel_token='0'*64))
    binary = work/'native/contract_probe'
    lines = []
    for row in cases.values():
        raw = json.dumps(row['request'])
        for kind, body in [('chat',raw), ('preflight','{"request":'+raw+'}')]:
            lines.append(json.dumps(dict(kind=kind,raw=body,report_plan=True)))
    proc = subprocess.run([binary], input='\n'.join(lines)+'\n', text=True,
                          check=True, capture_output=True, timeout=30)
    replies = list(map(json.loads,proc.stdout.splitlines()))
    assert not proc.stderr and replies[::2]==replies[1::2]
    return dict(binary=digest(binary), rows=dict(zip(cases,replies[::2],strict=True)))


def collect(work, paths, schema, cases):
    obs = dict(native=native(work,cases))
    data = json.dumps(cases).encode()
    site = subprocess.check_output([schema,'-IB','-c',
        'import sysconfig;print(sysconfig.get_path("purelib"))'],text=True).strip()
    for side, info in versions().items():
        home = work/side
        assert digest(work/(side+'.tar.gz'))==info['final_archive_sha256']
        assert {k:digest(home/k) for k in info['files']}==info['files']
        def run(tag):
            if tag.startswith('node-'):
                cmd = ['node',HERE/'read.mjs',home,paths[tag]]
            else:
                cmd = [sys.executable if tag=='python' else paths[tag],'-IB',HERE/'read.py',home]
                if tag!='python':
                    cmd.append(site)
            out = json.loads(subprocess.check_output(cmd,input=data,timeout=90))
            assert list(out)==[tag]
            return tag, out[tag]

        with ThreadPoolExecutor(3) as pool:
            obs[side] = dict(sdk=digest(home/SDK),archive=info['final_archive_sha256'],
                             readers=dict(pool.map(run,TAGS)))
    return obs


def expected(side, row):
    verdict = row['verdict']
    if verdict=='unbound' and side=='new':
        return [0,'stored Chat needs original input or history ID']
    if verdict=='stale':
        return [1,'stored Chat history changed']
    if verdict=='full' and side=='new':
        return [0,'invalid stored audio reference']
    if verdict=='switch':
        return [row['switch']+1,'stored Chat history changed']
    returned = verdict=='ok' or side=='old' and verdict in ('lost','full','unbound')
    return [len(row['wire']),row['finish'] if returned else 'stored Chat input mismatch']


def verify(record, rows):
    assert len(rows)==70 and Counter(r['verdict'] for r in rows.values())==dict(
        lost=25, full=2, ok=27, changed=10, switch=1, stale=2, unbound=3)
    assert len(record['native']['rows'])==63
    assert {k for k,r in rows.items() if 'messages' in r['request']} | {
        'parser-token-control'}==set(record['native']['rows'])
    for name,result in record['native']['rows'].items():
        if name=='pinned-wrong-input':
            assert not result['accepted'] and result['response']['error']['param']=='cancel_token'
        elif name.startswith('audio-reply-'):
            assert not result['accepted'] and result['response']['error']['message']==(
                'Expected an assistant audio id reference')
        elif name.startswith('audio-'):
            assert not result['accepted'] and 'plan' in result
            assert result['response']['error']['message']=='Audio history must be resolved before rendering'
        elif name in ('frames','timing','swap-frames','replace-source'):
            assert not result['accepted'] and 'media disabled' in result['response']['error']['message']
        else:
            assert result['accepted'], (name,result)
    for side, info in versions().items():
        assert record[side]['archive']==info['final_archive_sha256']
        readers = record[side]['readers']
        assert set(readers)==set(TAGS)
        for tag, modes in readers.items():
            names = {'standalone'} if tag=='python' else {'async'} if tag.startswith('node') else {'sync','async'}
            assert set(modes)==names
            for mode, outcomes in modes.items():
                assert set(outcomes)==set(rows)
                for name,row in rows.items():
                    assert outcomes[name]==expected(side,row), (side,tag,mode,name,outcomes[name])
    assert record['new']['sdk']==digest(ROOT/SDK)!=record['old']['sdk']
    print('Stored Chat: 63 native pairs, 770 reader pairs, 330 newly rejected, 297 accepted, 143 prior refusals')


def audit(record):
    info = read(HERE/'probe.json')
    assert info['result']['passed'] and record['native']['binary']==info['result']['binary_sha256']
    assert set(info['sources'])=={s for s in info['argv'] if s.endswith('.cpp')}
    for path,value in (info['sources']|info['headers']).items():
        assert digest(ROOT/path)==value
    v = versions()
    old,new = v['old'],v['new']
    assert old['final_archive_sha256']==new['previous_archive_sha256']!=new['final_archive_sha256']
    assert len(new['files'])==8 and new['files'].keys()==old['files'].keys()
    assert sorted(k for k,h in new['files'].items() if old['files'][k]!=h)==new['changed']==[
        'tools/examples/chat_client.py','tools/examples/js/chat_client.mjs']
    assert all(digest(ROOT/k)==h for k,h in new['files'].items())
    rerun = read(HERE/'regressions.json.gz')
    assert rerun==read(HERE.parent/'serve-chat-stored-presence-20261220/regressions.json.gz')
    assert sum(len(a) for a in rerun['standalone'].values())==54
    assert sum(len(a) for v in rerun['sdk'].values() for a in v.values())==272


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Run without optimization')
    cases = fixtures()
    if len(sys.argv)==4:
        work = Path(sys.argv[1]).resolve()
        result = collect(work,read(Path(sys.argv[2])),sys.argv[3],cases)
        (work/'observations.json.gz').write_bytes(gzip.compress(
            json.dumps(result,separators=(',',':'),sort_keys=True).encode(),mtime=0))
    else:
        assert len(sys.argv)==1
        result = read(HERE/'observations.json.gz')
        audit(result)
    verify(result,cases)
