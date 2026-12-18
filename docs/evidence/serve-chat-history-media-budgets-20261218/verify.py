"""Verify the saved L1 comparison without replaying large inputs."""
from pathlib import Path
from hashlib import sha256
import gzip
import json
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-audio-source-routing-20261218'


def load(name, root=HERE):
    data = (root/name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith('.gz') else data)


probe = load('probe.json')
previous = load('after-link.json', PRIOR)
assert probe['libraries']==previous['linked']
assert probe['source']==sha256((HERE/'probe.cpp').read_bytes()).hexdigest()
assert probe['manifest']==previous['manifest']==sha256(gzip.decompress((PRIOR/'sources.json.gz').read_bytes())).hexdigest()
sources = load('sources.json.gz', PRIOR)
for name in ('src/server/file_expansion.cpp','src/server/file_input.cpp',
             'include/q4t/server/file_input.h','src/server/chat_file_inputs.cpp'):
    assert sha256((ROOT/name).read_bytes()).hexdigest()==sources[name]

checks = {'vision','chat','preflight','ref-chat','ref-preflight',
          'application','stored','helper','application-original','stored-original','helper-original'}
results = load('results.json.gz')
before,after = results['before'],results['after']
expected = {'real':[200,1478,0,0], 'repeated':[200,1508,0,0], 'unresolved':[200,754,0,0],
            'images-at':[200,50000000,0,0], 'mixed-at':[200,50000000,0,0],
            'images-over':[413,37500000,1,1], 'file-over':[413,49999370,1,2],
            'image-over':[413,37500631,1,2], 'raw-image-over':[413,37500631,1,2]}
assert expected.keys()==before.keys()==after.keys()
assert len({entry['input_sha256'] for entry in after.values()})==len(expected)
for name,oracle in expected.items():
    assert before[name]['input_sha256']==after[name]['input_sha256']
    assert before[name]['native']==after[name]['native']==oracle
    assert before[name]['checks']==dict.fromkeys(checks,[])
    assert after[name]['checks'].keys()==checks
    status,_,row,slot=oracle
    for route,errors in after[name]['checks'].items():
        if status==200:
            assert not errors
            continue
        suffix = ['file','file_data'] if name=='file-over' else ['image_url','url']
        if 'preflight' in route:
            assert errors==[['request']]
        elif 'chat' in route:
            assert errors==[[]]
        elif route=='vision':
            assert errors==[['messages',row,'content',slot,*suffix]]
        else:
            field = 'original_content_parts' if route.endswith('-original') else 'content_parts'
            assert errors==[['data',row,field,slot,*suffix]]
details=load('paths.json')
assert len(details)==4
for route in ('chat','preflight'):
    for field,key in [('image_url','url'),('file','file_data')]:
        prefix=['request'] if route=='preflight' else []
        routes=details[route+'-'+field]
        assert routes and all(p==prefix+['messages',0,'content',1,field,key] for p in routes)
reports=load('reports.json.gz')
assert len(reports['jobs'])==len(reports['logs'])==6
assert {job[-1] for job in reports['jobs']}==set(reports['logs'])
assert sum(int(re.search(r'Ran (\d+) tests in [\d.]+s\n\nOK\n$',log)[1])
           for log in reports['logs'].values())==113
print('99 decisions verified, 44 invalid acceptances fixed, 55 retained, 113 tests passed')
