"""Verify the SDK target comparisons and the unchanged pagination results."""
from collections import Counter
from hashlib import sha256
import gzip
import json
from pathlib import Path
import re
import runpy

here = Path(__file__).resolve().parent
root = here.parents[2]
files = here.parent/'serve-file-page-recovery-20261217'
history = here.parent/'serve-chat-history-guard-20261217'


def digest(obj):
    return sha256(json.dumps(obj,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def regressions(data):
    prev = read(files/'clients.json.gz')
    assert data['files']==digest(prev)
    reports = [x for sdk in prev.values() for x in sdk['reports'].values()]
    assert sum(map(len,reports))==336
    assert sum(len(row['trace']) for cases in reports for row in cases.values())==432
    original = read(history/'clients.json.gz')['results']
    chats = {k:v for k,v in original.items() if k.startswith('python')}
    assert data['history']==digest(chats)
    assert sum(len(x) for sdk in chats.values() for x in sdk.values())==108
    return set(prev)


def units(data):
    assert len(data['logs'])==len(data['commands'])==4
    count = 0
    for command in data['commands']:
        suite = Path(command[-1])
        text = data['logs'][f'check-{suite.parent.name}-{suite.name}.log']
        if suite.suffix=='.py':
            assert text.endswith('OK\n')
            count += int(re.search(r'^Ran (\d+) tests ',text,re.M)[1])
        else:
            assert all('# '+k+' 0' in text for k in ('fail','skipped','cancelled','todo'))
            count += int(re.search(r'^# pass (\d+)',text,re.M)[1])
    assert count==67


def verify():
    data = read(here/'results.json.gz')
    units(data)
    versions = regressions(data)
    assert data['before'].keys()==data['after'].keys()==versions and len(versions)==6
    py = {k for k in versions if k.startswith('python-')}
    assert data['policy'].keys()==py and len(py)==4
    case = runpy.run_path(str(history/'cases.py'))['cases']()['original']
    detail = '/tenant/v1/chat/completions/'+case['id']
    messages = [[detail+'/messages',r['query']] for r in case['steps']]
    paths = dict(page=messages[:1],history=messages,
                 turn=[[detail,dict(q4t_history_id=case['expected'])],*messages])
    total = Counter()
    for version in versions:
        node = version not in py
        files_path = ['/tenant/v1/files',dict(limit='10000',order='desc')]
        if node:
            files_path.append('GET')
        paths['files']=[files_path]
        modes = ['async'] if node else ['sync','async']
        actions = ['files'] if node else paths
        defaults = ['defaults','fragment']+(['method','headers','signal'] if node else ['transport'])
        expected = {(mode,action,config) for mode in modes for action in actions
                    for config in ['clean','first',*defaults]+(['later'] if len(paths[action])>1 else [])}
        for old,new in zip(data['before'][version],data['after'][version],strict=True):
            mode, action, config, outcome, sent = new
            assert old[:3]==new[:3]
            expected.remove((mode,action,config))
            assert old[4] and old[3] in (40,1,'accepted')
            if config=='clean':
                assert new==old and sent==paths[action] and outcome==(40 if action=='files' else 'accepted')
                total['clean']+=1
            elif config in ('first','later'):
                length = 1 if config=='first' else 2
                assert old[4][length][0]=='/shifted'
                assert sent==old[4][:length]==paths[action][:length] and outcome=='redirect_error'
                total[config]+=1
            else:
                assert not sent and outcome=='rejected'
                total['blocked']+=1
            if config=='method':
                assert old[4][0][-1]=='DELETE'
                total['method']+=1
            if action=='files' and config in ('first','defaults','transport'):
                assert old[3]==1
                total['partial']+=1
        assert not expected
        if not node:
            policy = {(mode,action) for mode in modes for action in ('history','page')}
            for mode,action,config,outcome,sent in data['policy'][version]:
                policy.remove((mode,action))
                assert config=='retry' and outcome=='accepted'
                assert sent==paths[action][:1]+paths[action]
                total['retry']+=1
            assert not policy
    assert total==dict(clean=34,first=34,later=16,blocked=106,method=2,partial=28,retry=16)
    print('67 checks, 190 target pairs, 16 retry checks and 444 unchanged regression outcomes verified.')


if __name__=='__main__':
    verify()
