"""Check the native admission records, generated contracts and SDK page decisions offline."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from timeline import raw


def load(p):
    data = p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix == '.gz' else data)


def planner():
    current = load(HERE/'probe-build.json')
    previous = load(HERE.parent/'serve-program-choice-20261216/checks.json.gz')['builds']['after']
    for field in ('compiler','source_manifest','inputs','previous','changed','linked'):
        assert current[field] == previous[field]
    assert current['inputs'] == 1152 and len(current['linked']) == 14
    assert current['test_sources'] == {'probe.cpp':sha256((HERE/'probe.cpp').read_bytes()).hexdigest()}
    requests = raw()
    records = load(HERE/'native.json.gz')
    assert sha256(('\n'.join(requests.values())+'\n').encode()).hexdigest() == records['input_sha256']
    results = records['results']
    assert len(results) == 28 and results.keys() == requests.keys()
    good = {'omitted':1,'min-max':1,'negative-zero':1,'odd':1,'max-frames':1,'near-distinct':1,
            'two-videos':2,'eight-across':8,'eight-sources':8}
    assert {k:v for k,v in results.items() if 'error' not in v} == {k:dict(media=v) for k,v in good.items()}
    assert all(v['error']['code']=='invalid_request' for v in results.values() if 'error' in v)
    return results


def verify():
    data = load(HERE/'observations.json.gz')
    results = planner()
    good = {k:'error' not in r for k,r in results.items()}
    before = {'short','long','repeat','last-repeat','backwards','double-equal','reversed-zero','later-repeat',
              'nine-sources','nine-videos','nine-across'}
    unchanged_standard = before - {'repeat','last-repeat','reversed-zero','later-repeat'}
    for name in ('vision','chat','preflight','application','stored'):
        for mode in ('companion','standard'):
            for phase in ('before','after'):
                entries = data[phase][mode+'-'+name]
                extra = before if phase=='before' else unchanged_standard if mode=='standard' else set()
                assert {k:e['valid'] for k,e in entries.items()} == {k:v or k in extra for k,v in good.items()}
        for key in before:
            expected = results[key]['error']['param']
            if name in ('application','stored'):
                expected = expected.replace('messages[','data[').replace('.content[','.original_content_parts[')
            elif name=='preflight':
                expected = 'request.'+expected
            assert data['after']['companion-'+name][key]['paths'] == [expected]
    assert data['after']['python-helper'] == good
    assert set(data['sdk']) == {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1'}
    for name, row in data['sdk'].items():
        assert row == dict(version=name.split('-')[1],gets=30,decisions=dict(good,first=True,last=True))
    assert 'warning:' not in data['logs']['build']
    assert 'KeyError' in data['logs']['failed/test_stored_history']
    assert data['exit']['failed/test_stored_history'] != 0 and data['exit']['--check'] == 0
    for suite, count in [('test_history_association',19),('test_stored_history',9),('test_check_change',28)]:
        log = data['logs'][suite]
        assert data['exit'][suite] == 0 and f'Ran {count} tests' in log and log.strip().endswith('OK')
    print('PASS 28 CPU plans, 5 companion paths, 120 offline SDK reads, 56 focused tests, generated contracts.')


if __name__ == '__main__':
    verify()
