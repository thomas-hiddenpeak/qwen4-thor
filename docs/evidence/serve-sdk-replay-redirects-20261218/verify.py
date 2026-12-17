"""Check the extracted client delivery against the paired, network-free observations."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from cases import fixtures, eval_fixtures
METADATA = "serve-response-control-targets-20261218"

root = here.parents[2]


def identity():
    current = json.loads((here/'readback.json').read_bytes())
    previous = json.loads((here.parent/METADATA/'readback.json').read_bytes())
    assert previous['final_archive_sha256'] == current['previous_archive_sha256'] != current['final_archive_sha256']
    assert current['files'].keys() == previous['files'].keys() and len(current['files']) == 8
    changed = {p for p, sha in current['files'].items() if sha != previous['files'][p]}
    assert changed == set(current['changed']) == {
        'tools/serve_responses/stream_client.py',
        'tools/serve_responses/stream_client.d.mts',
        'tools/serve_responses/stream_client.mjs'}
    assert all(hashlib.sha256((root/p).read_bytes()).hexdigest() == sha for p, sha in current['files'].items())


def tests(data):
    assert len(data['commands']) == len(data['logs']) == 6
    total = 0
    for command in data['commands']:
        test = Path(command[-1])
        log = data['logs'][f'check-{test.parent.name}-{test.name}.log']
        if test.suffix == '.py':
            assert log.rstrip().endswith('OK')
            total += int(re.search(r'^Ran (\d+) tests ', log, re.M)[1])
        elif test.suffix == '.mjs':
            assert all('# '+k+' 0' in log for k in ('fail', 'cancelled', 'skipped', 'todo'))
            total += int(re.search(r'^# pass (\d+)', log, re.M)[1])
        else:
            assert test.name == '--check-semantics' and not log
    assert total == 481


def check_pairs(before, after, rows):
    versions = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                'node-6.34.0', 'node-7.47.0'}
    assert before.keys() == after.keys() == versions
    counts = Counter()
    targets = {r['name']: ['POST', '/gateway'+r['target']] for r in rows if 'target' in r}
    if 'eval_run' not in targets:
        detail = '/gateway/v1/responses/'+rows[0]['response_id']
        fields = '?include%5B%5D=file_search_call.results&include%5B%5D=web_search_call.results'
        targets.update(recover=['POST','/gateway/v1/responses'], stream=['POST','/gateway/v1/responses'],
                       retrieve=['GET',detail], project=['GET',detail+fields], cancel=['POST',detail+'/cancel'])
    assert len(targets)==len(rows)
    for sdk in sorted(versions):
        modes = ['sync','async'] if sdk.startswith('python-') else ['async']
        expected = {(mode,status,name) for mode in modes for name in targets
                    for status in (0,301,302,303,307,308)}
        if sdk.startswith('node-'):
            expected.update(('async', key, name) for key in ('body','headers','method','signal')
                            for name in targets if name not in ('retrieve','project','cancel'))
        for original, updated in zip(before[sdk], after[sdk], strict=True):
            assert original[:3] == updated[:3] and original[3]=='accepted'
            mode, status, name = original[:3]
            expected.remove((mode,status,name))
            method, path = targets[name]
            if isinstance(status, str):
                assert original[4]==[['PUT' if status=='method' else method, path]]
                assert updated[3:]==['rejected',[]]
                counts['overrides']+=1
            elif status:
                second = method if status in (307,308) else 'GET'
                assert original[4]==[targets[name],[second,'/gateway/v1/responses/resp_other/cancel']]
                assert updated[3:]==['redirect_error',[targets[name]]]
                counts['redirect']+=1
                counts['second_post']+=int(second=='POST')
            else:
                assert original==updated and updated[4]==[targets[name]]
                counts['clean']+=1
        assert not expected
    return counts


def verify():
    identity()
    data = json.loads(gzip.decompress((here/'results.json.gz').read_bytes()))
    tests(data)
    for name, digest in data['eval_sources']['updated'].items():
        assert hashlib.sha256((root/'tools/serve_responses'/name).read_bytes()).hexdigest()==digest
        assert digest!=data['eval_sources']['old'][name]
    main = check_pairs(data['before'],data['after'],fixtures()['rows'])
    evals = check_pairs(data['evals-old'],data['evals-updated'],eval_fixtures()['rows'])
    assert main == dict(clean=90,redirect=450,overrides=48,second_post=140)
    assert evals == dict(clean=30,redirect=150,overrides=24,second_post=60)
    print('481 tests and 792 SDK pairs checked. 120 controls, 600 redirects and 72 overrides.')


if __name__ == '__main__':
    verify()
