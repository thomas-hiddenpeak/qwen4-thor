"""Replay checks on both SDK observations without network access or SDK installs."""
from collections import Counter
import gzip
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.examples.test_response_project_receipt import RecordedResponses


def expected(label, expected, python, before):
    path = label.split('/')[0]
    state, methods, stages = ['intent'], ['call'], []
    retry = 'get' if path == 'poll' else 'lookup'
    if path != 'direct':
        methods.append(retry)
        stages.append('ResponsePending' if path=='poll' else 'APIConnectionError')
    if path == 'poll':
        state.append('call-id')
    ready = expected == 'ok' or (before and expected == 'fixed')
    if expected == 'refused':
        state.extend(['call-end','result'])
        stages.extend(['lookup_refused']*3)
    else:
        if ready:
            state.extend(['answer-events','answer-history','answer-id','answer-tip','claim','final','result'])
        else:
            methods.append(retry)
        stages.extend(['completed' if ready else 'lookup_invalid','completed','completed'])
        methods.append('answer')
    row = dict(stages=stages, methods=methods, state=sorted(state))
    if python:
        row.update(first_reads=int(ready),reads=int(expected!='refused'))
    return row


def verify():
    cases = dict(runpy.run_path(str(HERE/'cases.py'))['cases'](RecordedResponses().call))
    sdk = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    for phase in ('before','after'):
        rows = json.loads(gzip.decompress((HERE/(phase+'.json.gz')).read_bytes()))
        assert rows.keys() == sdk
        counts = Counter()
        for tag, modes in rows.items():
            python = tag.startswith('python-')
            labels = ('sync','async') if python else ('node',)
            assert modes.keys() == {m+'/'+r for m in labels for r in ('ordinary','beta')}
            for mode, table in modes.items():
                assert table.keys() == cases.keys()
                for key, row in table.items():
                    kind = cases[key]['expected']
                    want = expected(key,kind,python,phase=='before')
                    assert row == want, (phase,tag,mode,key,row,want)
                    counts[kind] += 1
        assert counts == dict(ok=80,fixed=80,invalid=60,refused=20)
        print(phase,dict(counts))


if __name__ == '__main__':
    verify()
