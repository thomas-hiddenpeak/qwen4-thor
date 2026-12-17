"""Check policy decisions and evidence identities without opening a media source."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0,str(HERE))
from cases import PNG, examples


def read(path):
    return json.loads(path.read_bytes())


def verify():
    link = read(HERE/'probe-link.json')
    prior = HERE.parent/'serve-chatkit-browser-retry-20261218'
    earlier = read(prior/'units-link.json')
    for field in ('linked','manifest','engine'):
        assert link[field] == earlier[field]
    assert link['inputs'] == {'probe.cpp':sha256((HERE/'probe.cpp').read_bytes()).hexdigest()}
    assert PNG in (ROOT/'tests/server_media_admission_test.cpp').read_text().replace('"\n    "', '')
    data = json.loads(gzip.decompress((HERE/'observations.json.gz').read_bytes()))
    for path,(old,new) in data['pins'].items():
        assert sha256((ROOT/path).read_bytes()).hexdigest()==new
        assert (old!=new)==(path in {'tools/serve_protocol/check_contract.py',
            'tools/serve_protocol/build_contract.py','docs/serve-application-v1.schema.json',
            'docs/serve-vision-request-v1.schema.json','docs/serve-openapi-bundle-v1.json'})
    before,after = data['before'],data['after']
    expected = {k:valid for k,_,valid in examples()}
    assert before.keys()==after.keys()==expected.keys() and len(expected)==66 and sum(expected.values())==22
    missed = {'chat':set(), 'preflight':set(), 'page':set()}
    for case, valid in expected.items():
        old = before[case]
        assert old['expected'] is old['python'] is old['node'] is valid
        assert old['native']!='fixture' and (old['native']=='ok')==valid
        assert after[case]==dict(expected=valid,chat=valid,preflight=valid,page=valid)
        for field in missed:
            if old[field]!=valid:
                assert old[field] is True and not valid
                missed[field].add(case)
    assert missed['page']=={'image-inferred-cache','video-inferred-cache'}
    assert missed['chat']==missed['preflight'] and len(missed['chat'])==32
    assert missed['page'] < missed['chat']
    assert data['generated'] is True and data['initial_audio_error']=='ValidationError: invalid media base64'
    assert re.fullmatch('[a-f0-9]{64}',data['initial_audio_failure'])
    assert len(data['logs'])==7
    total=0
    for log in data['logs'].values():
        assert log.rstrip().endswith('OK')
        total+=int(re.search(r'^Ran (\d+) tests in ',log,re.M)[1])
    assert total==147
    print('Verified 66 native CPU decisions, 198 matching contract decisions, 147 tests.')


if __name__=='__main__':
    verify()
