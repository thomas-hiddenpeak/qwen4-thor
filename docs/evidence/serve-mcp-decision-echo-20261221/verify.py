"""Verify every write, lookup, decision and last confirmed cursor without contacting a service."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
V = runpy.run_path(str(HERE/'collect.py'))
BASE = V['BASE']


def archives():
    new,old=[json.loads((p/'readback.json').read_bytes()) for p in (HERE,V['PRIOR'])]
    assert new['previous_archive_sha256']==old['final_archive_sha256']!=new['final_archive_sha256']
    assert len(new['files'])==8 and new['files'].keys()==old['files'].keys()
    assert sorted(k for k,v in new['files'].items() if old['files'][k]!=v)==new['changed']==[
        'tools/serve_responses/stream_client.'+s for s in ('mjs','py')]
    for name,digest in new['files'].items():
        assert sha256((V['ROOT']/name).read_bytes()).hexdigest()==digest
    initial=json.loads((HERE/'initial-readback.json').read_bytes())
    assert initial['previous_archive_sha256']==old['final_archive_sha256']
    assert initial['final_archive_sha256'] not in (new['final_archive_sha256'],old['final_archive_sha256'])
    assert initial['files'].keys()==new['files'].keys()


def check(path,phase):
    rows=V['V']['cases']()['rows']
    assert len(rows)==184
    pairs={('beta-' if beta else '')+name:(row,beta) for name,row in rows.items() for beta in (False,True)}
    versions=json.loads(gzip.decompress(path.read_bytes()))
    assert set(versions)==set(BASE['VERSIONS'])
    counts,requests=Counter(),Counter()
    for tag,data in versions.items():
        assert data['version']==tag.split('-')[1]
        modes=('node',) if tag.startswith('node-') else ('sync','async_')
        assert set(data)=={'version',*modes}
        for mode in modes:
            assert data[mode].keys()==pairs.keys()
            for label,(row,beta) in pairs.items():
                stage=row['expected'] if phase=='old' else row['target']
                if phase=='initial' and tag=='python-2.8.1':
                    if '/only/' in label and label.endswith(('/reason','/null','/empty')):
                        stage=row['expected']
                    if '/only/' not in label and label.endswith('/match'):
                        stage='protocol'
                before=[row.get('position'),False]
                after=before
                value=None
                if stage in ('approved','denied'):
                    proposal=row['source']['review'][0]['proposal']
                    value=[row['rid'],proposal['id'],proposal['arguments'],
                           'completed' if stage=='approved' else 'failed']
                    if row['mode']=='resume':
                        after=[12,True]
                sent=BASE['expected_operation'](label,row,beta,tag)
                expected=[stage,sent,before,after,value]
                actual=data[mode][label]
                assert json.dumps(actual,sort_keys=True)==json.dumps(expected,sort_keys=True),(
                    phase,tag,mode,label,stage,actual[0],actual[2:4])
                assert len(sent)==2
                counts[stage]+=1
                requests[row['mode']]+=1
    assert requests==dict.fromkeys(('key','stream','get','resume'),920)
    assert counts=={'old':dict(approved=1840,denied=1840),
                    'initial':dict(approved=496,denied=496,protocol=2688),
                    'new':dict(approved=480,denied=480,protocol=2720)}[phase]
    print(phase,dict(counts),dict(requests))


if __name__=='__main__':
    archives()
    for phase in ('old','initial','new'):
        check(HERE/(phase+'.json.gz'),phase)
    regression=json.loads(gzip.decompress((HERE/'regression.json.gz').read_bytes()))
    baseline=json.loads(gzip.decompress((V['SOURCE']/'observed.json.gz').read_bytes()))['new']
    assert json.dumps(regression,sort_keys=True)==json.dumps(baseline,sort_keys=True)
    assert sum(len(rows) for group in regression.values()
               for mode,rows in group.items() if mode!='version')==6560
    print('6560 prior mixed follow-ups unchanged')
