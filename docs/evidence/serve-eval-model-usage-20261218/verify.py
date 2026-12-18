"""Check packaged reader identities and paired OpenAI SDK outcomes without model use."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from cases import fixture, verdicts

SDKS = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}


def check_sources():
    reader = json.loads((HERE/'reader.json').read_bytes())
    assert reader['files'].keys() == {'LICENSE'} | {
        'tools/serve_responses/eval_client.'+ext for ext in ('mjs','py','d.ts','d.mts')}
    before = HERE.parent/'serve-sdk-replay-redirects-20261218/change-validation.json'
    expected = json.loads(before.read_bytes())['inputs']
    assert reader['prior'].keys() == {name for name in reader['files'] if name.endswith(('.mjs','.py'))}
    assert all(reader['prior'][k]==expected[k] for k in reader['prior'])
    for name, digest in reader['files'].items():
        assert sha256((ROOT/name).read_bytes()).hexdigest()==digest


def check_pairs(pair, rows):
    assert pair['before'].keys() == pair['after'].keys() == SDKS
    counts = Counter()
    for sdk in SDKS:
        old, new = (pair[version][sdk] for version in ('before','after'))
        modes = {'async_'} if sdk.startswith('node-') else {'sync','async_'}
        assert old.keys()==new.keys()==modes|{'version'}
        assert old['version']==new['version']==sdk.partition('-')[2]
        for mode in modes:
            for row, prior, now in zip(rows, old[mode], new[mode], strict=True):
                assert prior[0]==now[0]==row['name']
                if row['accept']:
                    assert prior[1]==now[1]=='same'
                    counts['retained']+=1
                else:
                    assert now[1]=='rejected' and prior[1] in ('same','altered','rejected')
                    counts['previously_rejected' if prior[1]=='rejected' else 'fixed']+=1
    return counts


def main():
    check_sources()
    record = json.loads(gzip.decompress((HERE/'results.json.gz').read_bytes()))
    assert check_pairs(record['usage'],fixture()['rows'])=={
        'fixed':556, 'previously_rejected':74, 'retained':1290}
    assert check_pairs(record['verdicts'],verdicts()['rows'])=={
        'fixed':228, 'previously_rejected':72, 'retained':90}
    logs = record['logs']
    assert logs['before-totals.log'].rstrip().endswith('FAILED (failures=6)')
    tests = logs['test_eval_client.py.log']
    assert 'Ran 15 tests' in tests and tests.rstrip().endswith('OK')
    for name in ('test_eval_required_fields.mjs','test_eval_pages.mjs'):
        lines = logs[name+'.log'].splitlines()
        assert {'# pass 1','# skipped 0','# fail 0','# cancelled 0'} <= set(lines)
        report = json.loads(next(line[2:] for line in lines if line.startswith('# {')))
        assert report['version']=='7.47.0'
        if name=='test_eval_required_fields.mjs':
            assert report['source_responses']==175 and report['distinct_bodies']==99
            assert report['required_fields']==31 and report['nested_run_cases']==16
        else:
            assert report['write_lookups']==7 and report['identity_scenarios']==20
    for sdk in ('node-6.34.0','node-7.47.0'):
        assert logs[sdk+'.types.log'].strip()=='Version 5.9.3'
    print('Verified 2310 paired SDK cases. Retained 1380 valid, rejected 930 malformed, corrected 784.')


if __name__=='__main__':
    main()
