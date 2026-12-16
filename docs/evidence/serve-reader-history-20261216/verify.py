"""Replay the checked inputs and verify the observed native, client and SDK decisions."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from replay import samples


def read(name, parent=HERE):
    data = (parent/name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith('.gz') else data)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def native(report):
    prior = HERE.parent / 'serve-grammar-step-deadline-20261216'
    anchor = read('native.json',prior)
    sources = read('sources.json.gz',prior)
    delta = 'src/server/schema_idna.cpp'
    assert len(sources)==1152 and digest(ROOT/delta)!=sources[delta]
    for path, expected in sources.items():
        if path.startswith('src/server/') and path!=delta:
            assert digest(ROOT/path)==expected
    for stem, label in [('native','open'),('reference','refs')]:
        build = report['build'][stem]
        assert build['predecessor_manifest']==anchor['source_manifest']
        assert build['linked']['libq4t_server.a']==anchor['server']
        assert build['test_sources']=={stem+'.cpp':digest(HERE/(stem+'.cpp')), 'schema_idna.cpp':digest(ROOT/delta)}
        lines = report['logs'][label].splitlines()
        if stem=='reference':
            assert lines==['restored=1 activated=1 wrong_tenant=404']*3
            continue
        expected=[]
        for mode, retained in [('cmp_standalone',4),('cmp_auto',3)]:
            for count in (5,retained,0):
                expected.append(f'{mode} prefix={count} active=1')
                if count:
                    expected.append(f'{mode} changed={count} rejected=1')
            expected.append(f'{mode} wrong_tenant=1')
        assert lines==expected+[f'reasoning omitted={n} active=1' for n in (0,1,2,5)]


def clients(report,cases):
    current=read('readback.json')
    previous=read('readback.json',HERE.parent/'serve-reader-formats-20261216')
    assert current['previous_archive_sha256']==previous['final_archive_sha256']
    assert current['files'].keys()==previous['files'].keys() and len(current['files'])==8
    assert len(current['changed'])==3
    for path,value in current['files'].items():
        assert digest(ROOT/path)==value
        assert (previous['files'][path]!=value)==path.startswith('tools/serve_responses/')

    for version,results in report['direct'].items():
        assert results['py']==results['mjs'] and results['py'].keys()==cases.keys()
        for name,case in results['py'].items():
            assert case['good']=='docs/MODEL.md'
            expected = 'docs/MODELXmd' if version=='prior' and name!='replace-after' else 'rejected'
            assert case['bad']==expected
    assert set(report['direct'])=={'prior','current'}
    logs=report['logs']
    assert 'Ran 153 tests' in logs['check-02.py'] and logs['check-02.py'].strip().endswith('OK')
    assert '# pass 144\n# fail 0' in logs['check-02.mjs'] and '# skipped 0' in logs['check-02.mjs']
    assert logs['types']=='Version 5.9.3\nPASS\n'


def sdk(report,cases):
    run=report['sdk']
    assert len(cases)==8 and sum(row['history'] is not None for row in cases.values())==5
    assert run['payload']==sha256(json.dumps(cases).encode()).hexdigest() and not run['network']
    assert set(run['results'])=={'node-6.34.0','node-7.47.0','python-2.8.1',
                                 'python-2.33.0','python-3.42.1','python-3.55.1'}
    total=0
    for name, trace in run['results'].items():
        assert trace['version']==name.split('-')[1] and trace['cases'].keys()==cases.keys()
        for key,entries in trace['cases'].items():
            data=cases[key]
            assert 'private-catalog-marker' not in json.dumps(data['request'])
            assert set(entries)==({'node'} if name.startswith('node') else {'sync','asynchronous'})
            for row in entries.values():
                assert row['calls']==['POST','GET','GET','GET'] and row['status']=='completed'
                assert row['position']==data['last'] and row['id']==data['id']
                assert row['version']==data['version'] and row['tools']==['read_project_record']
                assert row['failures']==[dict(id=data['id'],position=data['position'],saw_output=False,
                                              exception='ResponseStreamProtocolError')]*2
                total+=1
    assert total==80


if __name__=='__main__':
    evidence=read('observations.json.gz')
    data=samples(ROOT)
    native(evidence)
    clients(evidence,data)
    sdk(evidence,data)
    print('Verified 19 native observations, 297 reader tests, 80 recoveries and 160 rejected deliveries.')
