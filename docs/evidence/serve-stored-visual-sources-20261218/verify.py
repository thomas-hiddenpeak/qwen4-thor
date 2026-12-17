"""Check paired stored-message reads without running clients or fetching media."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
VALID = {'inline','raw-source','remote','url-limit','remote-project','video'}
IMAGES = {'authority','empty-host','control','backslash','too-long','data-type',
          'empty','padding','alphabet'}
FRAMES = {'remote-frame','webp-frame','bad-frame','pad-frame'}
ERRORS = {k:['content_parts',0,'image_url'] for k in IMAGES}
ERRORS.update({k+'-project':['original_content_parts',0,'image_url'] for k in IMAGES})
ERRORS.update({k:['original_content_parts',0,'video_frames',1] for k in FRAMES})
ERRORS['raw-visible'] = ['content_parts',0]


def verify():
    trace = json.loads(gzip.decompress((HERE/'observations.json.gz').read_bytes()))
    for key,(old,new) in trace['pins'].items():
        assert (old!=new)==(key=='tools/serve_protocol/check_contract.py')
        assert sha256((ROOT/key).read_bytes()).hexdigest()==new
    versions = {'python-'+v for v in ('2.8.1','2.33.0','3.42.1','3.55.1')}
    assert trace['before'].keys()==trace['after'].keys()==versions
    labels = VALID.union(ERRORS)
    cases = trace['fixtures']['cases']
    assert trace['node'].keys()==cases.keys()==labels and len(labels)==29
    for label,length in [('url-limit',8192),('too-long',8193)]:
        url = cases[label]['data'][0]['content_parts'][0]['image_url']['url']
        assert len(url.encode())==length
    for sdk in versions:
        a,b = (trace[k][sdk] for k in ('before','after'))
        assert a['version']==b['version']==sdk.split('-')[1]
        assert a['gets']==b['gets']==58
        assert a['decisions'].keys()==b['decisions'].keys()==labels
        for key in VALID:
            assert a['decisions'][key]==b['decisions'][key]==[True,True,True]
            assert trace['node'][key] is True
        for key,fields in ERRORS.items():
            check,sdk_result,restored = b['decisions'][key]
            assert a['decisions'][key]==[True,True,restored]
            assert check==sdk_result==['data',0,*fields]
            assert all(isinstance(v,str) and v for v in (restored,trace['node'][key]))
    counts = dict(stored_history=23, candidate_inputs=10, chat_audio=9, contract=42,
                  file_inputs=4, generation_schema=34, history_association=22)
    assert {c[-1] for c in trace['commands']}==set(trace['logs'])
    assert len(trace['logs'])==len(counts)
    for name,log in trace['logs'].items():
        count = counts[Path(name).stem.removeprefix('test_')]
        assert log.count(' ... ok\n')==count and f'Ran {count} tests in ' in log
        assert log.rstrip().endswith('OK')
    print('144 tests. Of 232 paired SDK reads, 48 accepted and 184 corrected. Node agrees on 29.')


if __name__=='__main__':
    verify()
