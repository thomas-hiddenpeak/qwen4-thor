"""Replay L1 native contracts and pinned clients. No model, listener or tool execution."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import gzip
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PREV = HERE.parent/'serve-chat-stored-turn-wire-20261221'
ROOT = HERE.parents[2]
sys.path.insert(0,str(HERE))
from fixtures import TEXT, bodies, fixtures, split_probes
from review_controls import check_review

SDK = Path('tools/serve_chat_storage/python_client.py')
TAGS = ('python', 'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0')
SIDES = ('old','new')


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def probe(binary, rows):
    lines = ''.join(json.dumps(row)+'\n' for row in rows)
    proc = subprocess.run([binary],input=lines,text=True,capture_output=True,check=True,timeout=40)
    assert not proc.stderr
    return list(map(json.loads, proc.stdout.splitlines()))


def native(work, binary):
    parser = work/'parser'
    assert digest(binary)==read(PREV/'probe.json')['result']['binary_sha256']
    assert digest(parser)==read(HERE/'parser.json')['binary_sha256']
    cases = dict(bodies())
    lines = []
    for body in cases.values():
        for kind, obj in [('chat',body), ('preflight',dict(request=body))]:
            lines.append(dict(kind=kind,raw=json.dumps(obj),report_plan=True))
    replies = probe(binary, lines)
    assert replies[::2]==replies[1::2]
    parsed = probe(parser, split_probes())
    return dict(contract=digest(binary), parser=digest(parser),
                inputs=dict(zip(cases,replies[::2],strict=True)), output=parsed)


def versions():
    return dict(old=read(PREV/'readback.json'),new=read(HERE/'readback.json'))


def collect(work, binary, paths, schema):
    obs = dict(native=native(work,binary))
    caps, post, get = fixtures(obs['native']['inputs'])
    site = subprocess.check_output([schema,'-IB','-c',
        'import sysconfig;print(sysconfig.get_path("purelib"))'],text=True).strip()
    for side, info in versions().items():
        home = work/side
        assert digest(work/(side+'.tar.gz'))==info['final_archive_sha256']
        assert {k:digest(home/k) for k in info['files']}==info['files']
        def run(tag):
            send = None
            if tag.startswith('node-'):
                cmd = ['node',PREV/'read.mjs',home,paths[tag]]
                send = ['node',HERE/'send.mjs',home,paths[tag],tag]
            else:
                cmd = [sys.executable if tag=='python' else paths[tag],'-IB',PREV/'read.py',home]
                if tag!='python':
                    cmd.append(site)
                else:
                    send = [sys.executable,'-IB',HERE/'send.py',home]
            def results(argv, body):
                return json.loads(subprocess.check_output(argv,input=json.dumps(body).encode(),timeout=90))
            result = {}
            if send:
                result['post'] = results(send,dict(caps=caps,rows=post))
            data = results(cmd,get)
            assert list(data)==[tag]
            return tag,dict(result,get=data[tag])
        with ThreadPoolExecutor(3) as pool:
            obs[side] = dict(sdk=digest(home/SDK),archive=info['final_archive_sha256'],
                             clients=dict(pool.map(run,TAGS)))
    return obs


def post_expected(side, name, row):
    unknown = [409,'stored_write_outcome_unknown']
    mode, kind = row['mode'], row['verdict']
    if side=='old':
        # The old sender also forwarded simultaneous prompt and messages.
        return [[mode],unknown] if name in ('unparsed-2','selector-10') else [[],'invalid']
    if kind=='reject':
        return [[],'invalid']
    if kind=='ok':
        result = [row['finish'],dict(role='assistant',content=TEXT)]
    elif kind=='missing':
        result = unknown
    elif kind=='backend':
        result = [503,'audio_output_backend_unavailable']
    else:
        assert kind in ('mixed','changed','truncated')
        result = 'invalid'
    return [[mode],result]


def get_expected(side, name, row):
    kind = row['verdict']
    if side=='old':
        if row['request'].get('parse_response') is False:
            return [0,'expected the original stored Chat request']
        if name.endswith('-tool'):
            return [1,'tool outside request selection']
        if kind!='changed':
            return [2,row['finish']]
    return dict(ok=[2,row['finish']],changed=[2,'stored Chat input mismatch'],
                parsed=[0,'invalid parse_response'],mixed=[1,'parsed fields in raw Chat output'])[kind]


def verify(obs):
    data = obs['native']
    a, b = read(PREV/'probe.json'),read(HERE/'parser.json')
    assert a['protocol_header_sha256']==b['protocol_header_sha256']
    assert data['contract']==a['result']['binary_sha256'] and data['parser']==b['binary_sha256']
    for info in (a,b):
        assert set(info['sources'])=={k for k in info['argv'] if k.endswith('.cpp')}
        for k,h in (info['sources']|info['headers']).items():
            assert digest(ROOT/k)==h,k
    assert set(data['inputs'])==set(dict(bodies())) and len(data['inputs'])==101
    for request, value in zip(split_probes(), data['output'], strict=True):
        text = ''.join(request['chunks'])
        assert text==TEXT and value['message']==dict(role='assistant',content=text)
        assert all(set(delta)=={'content'} for delta in value['deltas'])
        assert ''.join(delta['content'] for delta in value['deltas'])==text
    _, post, get = fixtures(data['inputs'])
    assert Counter(r['verdict'] for r in post.values())==dict(
        ok=48,mixed=96,changed=8,truncated=24,reject=61,backend=2,missing=38)
    assert Counter(r['verdict'] for r in get.values())==dict(ok=8,mixed=16,changed=4,parsed=2)
    review = json.loads(gzip.decompress((HERE/'review.json.gz').read_bytes()))
    assert review['first_package']['final_archive_sha256']=='b43e4267cb2084ed63d39b9188df032c47b2f496ec686a5451ac0e65f4063239'
    check_review(review, post, TEXT)
    v = versions()
    old,new = v['old'],v['new']
    assert old['final_archive_sha256']==new['previous_archive_sha256']!=new['final_archive_sha256']
    assert len(new['files'])==8 and new['files'].keys()==old['files'].keys()
    assert sorted(k for k,h in new['files'].items() if old['files'][k]!=h)==new['changed']==[
        'tools/examples/chat_client.py','tools/examples/js/chat_client.mjs']
    assert all(digest(ROOT/k)==h for k,h in new['files'].items())
    assert obs['old']['sdk']==read(PREV/'change-validation.json')['inputs'][SDK.as_posix()]
    assert obs['new']['sdk']==digest(ROOT/SDK)
    for side,version in v.items():
        assert obs[side]['archive']==version['final_archive_sha256']
        clients = obs[side]['clients']
        assert set(clients)==set(TAGS)
        for tag, result in clients.items():
            modes = {'standalone'} if tag=='python' else {'async'} if tag.startswith('node-') else {'sync','async'}
            if len(modes)==1:
                assert result['post'].keys()==post.keys()
                for name, row in post.items():
                    assert result['post'][name]==post_expected(side,name,row),(side,tag,name,result['post'][name])
            assert set(result['get'])==modes
            for values in result['get'].values():
                assert values.keys()==get.keys()
                for name,row in get.items():
                    assert values[name]==get_expected(side,name,row),(side,tag,name,values[name])
    print(len(data['inputs']),'native pairs,',len(data['output']),'splits,',
          3*len(post),'POST pairs,',11*len(get),'stored-turn pairs')


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Run without optimization')
    if len(sys.argv)==5:
        work = Path(sys.argv[1]).resolve()
        obs = collect(work,Path(sys.argv[2]),read(Path(sys.argv[3])),sys.argv[4])
        verify(obs)
        (work/'observations.json.gz').write_bytes(gzip.compress(
            json.dumps(obs,separators=(',',':'),sort_keys=True).encode(),mtime=0))
    else:
        assert len(sys.argv)==1
        verify(json.loads(gzip.decompress((HERE/'observations.json.gz').read_bytes())))
