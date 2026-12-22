"""Check one Chat endpoint and credential context over a turn, history and reduced page."""
from collections import Counter
import gzip
from hashlib import sha256
import io
import json
import tarfile
import tempfile
from pathlib import Path
import subprocess
import sys
from urllib.parse import parse_qsl,urlsplit

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
NODE=['node-6.34.0','node-7.47.0']
MODES=['python',*NODE]


def sample():
    stored=json.load(gzip.open(HERE.parent/'serve-chat-mixed-history-20261212/http.json.gz'))
    detail=json.loads(stored[1]['body'])
    request=stored[1]['request']
    assert request['store'] is True and detail['id']==stored[3]['path'].split('/')[4]
    items=[item for page in stored[3:5] for item in json.loads(page['body'])['data']]
    assert len(items)==len(request['messages'])==6
    def page(rows,more):
        return [200,dict(object='list',data=rows,first_id=rows[0]['id'],last_id=rows[-1]['id'],has_more=more)]
    pages=[page(items[:4],True),[503,dict(error=dict(code='chat_page_memory_exhausted'))],
           page(items[4:5],True),page(items[5:],False)]
    return dict(detail=detail,body=request,pages=pages,tag='a'*32,
                shared=['control','prefix','transport','wrong-tag','lost'],python=['key'],node=['org','custom'])


def collect(root,settings):
    payload=json.dumps(sample(),ensure_ascii=False).encode()
    def run(cmd):
        return json.loads(subprocess.check_output(cmd,input=payload,cwd=root,timeout=45))
    records={'python':run([sys.executable,'-IB',HERE/'probe.py'])}
    for tag in NODE:
        version,rows=run(['node',HERE/'probe.mjs',settings[tag]])
        assert tag=='node-'+version
        records[tag]=rows
    return records



PYTHON=['python-'+tag for tag in ('2.8.1','2.33.0','3.42.1','3.55.1')]


def python_sdk(settings,schema):
    site=subprocess.check_output([schema,'-IB','-c','import sysconfig;print(sysconfig.get_path("purelib"))'],
                                 text=True).strip()
    payload=json.dumps(sample(),ensure_ascii=False).encode()
    results={}
    for label in PYTHON:
        group=json.loads(subprocess.check_output([settings[label],'-IB',HERE/'sdk.py',site],
                                                 input=payload,cwd=ROOT,timeout=60))
        assert 'python-'+group.pop('version')==label
        results[label]=group
    return results


def check(before):
    data=sample()
    root='/chat/completions/'+data['detail']['id']
    records=json.load(gzip.open(HERE/('before.json.gz' if before else 'after.json.gz')))
    counts=Counter()
    assert set(records)==set(MODES)
    for mode,rows in records.items():
        python=mode=='python'
        cases=data['shared']+data['python' if python else 'node']
        assert len(rows)==5*len(cases)
        for route in ('turn','messages'):
            turn=route=='turn'
            for when in ([0,1,2] if turn else [0,1]):
                for case in cases:
                    verdict,trace=rows[f'{route}/{when}/{case}']
                    env=case=='org' or case=='custom' and mode.startswith('node-7')
                    stopped=env and not before
                    assert verdict==('stopped' if stopped else
                                     {'wrong-tag':'rejected','lost':'lost'}.get(case,'ok'))
                    assert len(trace)==(when+1 if stopped else 4+int(turn))
                    drift=False
                    for i,(address,key,transport,org,scope) in enumerate(trace):
                        later=before and i>when
                        reread=later and (not python or turn and when==0)
                        prefix='/other' if reread and case=='prefix' else '/project'
                        assert key is (not (reread and case=='key'))
                        assert transport==('late' if later and case=='transport' else 'original')
                        assert org==('other' if later and case=='org' else None)
                        assert scope==('next' if later and env and case=='custom' else None)
                        drift |= prefix!='/project' or not key or transport!='original' or bool(org or scope)
                        path=prefix+'/v1'+root
                        query={'q4t_history_id':data['tag']}
                        j=i-int(turn)
                        if j>=0:
                            path+='/messages'
                            query.update(order='asc',limit='4' if j<2 else '1')
                            if j:
                                query['after']=data['pages'][2 if j==3 else 0][1]['last_id']
                        uri=urlsplit(address)
                        assert uri.scheme=='https' and uri.netloc=='fixture.invalid' and uri.path==path and not uri.fragment
                        assert sorted(parse_qsl(uri.query,keep_blank_values=True))==sorted(query.items())
                    counts['changed' if drift else verdict]+=1
                    counts['GET']+=len(trace)
    assert counts==(dict(changed=42,ok=28,rejected=15,lost=15,GET=460) if before else
                    dict(ok=55,stopped=15,rejected=15,lost=15,GET=418))
    print('original' if before else 'current',dict(counts))
    return records



def sdk_check(before):
    data=sample()
    source=HERE/('sdk-before.json.gz' if before else 'sdk-after.json.gz')
    table=json.load(gzip.open(source))
    assert set(table)==set(PYTHON)
    count=Counter()
    for tag,groups in table.items():
        assert set(groups)=={'sync','async_'}
        for group in groups.values():
            assert len(group)==23
            for route in ('turn','messages','plain'):
                turn=route=='turn'
                plain=route=='plain'
                for case in ('control','settings','dynamic','environment','shared','reduce','wrong','lost'):
                    if plain and case=='reduce':
                        continue
                    verdict,trace=group[route+'/'+case]
                    stop=not before and case in ('shared','reduce')
                    expected='stopped' if stop else {'wrong':'rejected','lost':'lost'}.get(case,'ok')
                    assert verdict==expected
                    n=2 if plain else 4+int(turn)
                    if stop:
                        n=1 if case=='shared' else 2+int(turn)
                    assert len(trace)==n
                    drift=False
                    for i,(url,key,org,project,scope,late) in enumerate(trace):
                        initial=case=='environment'
                        changed=before and i>0 and case in ('settings','dynamic')
                        extra=before and (initial and tag.startswith('python-3.') or
                                          case=='shared' and i>0 or case=='reduce' and i>int(turn)+1)
                        defaults=[None,None,None,None] if initial else ['one','original','first',None]
                        fields=[org,project,scope,late]
                        assert key is True
                        assert [org,project]==(['other','other'] if initial and before else defaults[:2])
                        assert scope==('other' if changed else defaults[2])
                        assert late==('other' if extra else None)
                        drift |= fields!=defaults
                        uri=urlsplit(url)
                        path='/project/v1/chat/completions/'+data['detail']['id']
                        query={'q4t_history_id':data['tag']}
                        j=i-int(turn)
                        if j>=0:
                            path+='/messages'
                            query.update(order='asc',limit='4' if j<2 else '1')
                            if j:
                                query['after']=data['pages'][2 if j==3 else 0][1]['last_id']
                        assert uri.scheme=='https' and uri.netloc=='fixture.invalid' and uri.path==path
                        assert not uri.fragment and sorted(parse_qsl(uri.query,keep_blank_values=True))==sorted(query.items())
                    count['changed' if drift else verdict]+=1
                    count['GET']+=len(trace)
    assert count==(dict(changed=112,ok=24,rejected=24,lost=24,GET=688) if before else
                   dict(ok=96,stopped=40,rejected=24,lost=24,GET=592))
    print('SDK original' if before else 'SDK current',dict(count))
    return table


def package(archive,sdk):
    sys.path.insert(0,str(ROOT))
    from tools.ci import client_handoff as distro
    proof=json.loads((HERE/'readback.json').read_bytes())
    assert set(proof['files'])==set(distro.FILES)
    raw=archive.read_bytes()
    distro.verify_archive(io.BytesIO(raw),proof['final_archive_sha256'],proof['files'])
    with tempfile.TemporaryDirectory(dir=archive.resolve().parent) as tmp:
        root=Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as members:
            for name,digest in proof['files'].items():
                path=root/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(members.extractfile(name).read())
                assert sha256(path.read_bytes()).hexdigest()==digest
        return collect(root,sdk)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Run with assertions enabled')
    sdk_check(True)
    expected=sdk_check(False)
    check(True)
    result=check(False)
    if len(sys.argv)==4:
        sdk=json.loads(Path(sys.argv[2]).read_bytes())
        assert python_sdk(sdk,sys.argv[3])==expected
        assert collect(ROOT,sdk)==result
        assert package(Path(sys.argv[1]),sdk)==result
        print('checkout and isolated archive matched all 100 records. Python SDK matched all 184 records')
    elif len(sys.argv)!=1:
        raise SystemExit('Optionally supply archive, SDK path table and schema Python under a lease')
