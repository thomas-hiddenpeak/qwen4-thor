"""Verify SDK dispatch traces, including original redirect and copy failures."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[2]/'tools/serve_responses'
VERSIONS = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1',
            'node-6.34.0','node-7.47.0'}
METHODS = {
    'batch': ('POST','/batches'),
    'create': ('POST','/containers'),
    'update': ('POST','/vector_stores/vs_1'),
    'copy': ('POST','/containers/cntr_1/files'),
    'delete': ('DELETE','/files/file_1'),
    'chat': ('POST','/chat/completions'),
    'generic': ('POST','/agents/sessions'),
    'receipt': ('POST','/files?q4t_replay_only=true'),
}
REDIRECTS = {301,302,303,307,308}


def check_clients(clients, guarded, batch=False):
    assert set(clients)==VERSIONS
    actions = {'batch'} if batch else set(METHODS)-{'batch'}
    if not guarded:
        actions.remove('receipt')
    scenarios = REDIRECTS | {200,429,503,'lost'} if guarded else {307,308}
    expected = {(a,s) for a in actions for s in scenarios}
    count = 0
    for sdk,result in clients.items():
        node = sdk.startswith('node-')
        modes = {'async_'} if node else {'sync','async_'}
        assert result.keys()==modes|{'version'} and result['version']==sdk.split('-')[1]
        for mode in modes:
            records = result[mode]
            assert len(records)==len(expected) and {(r[0],r[1]) for r in records}==expected
            for kind,status,outcome,sent,reuse_stopped in records:
                method,path = METHODS[kind]
                first = [method,'/gateway/v1'+path,'0']
                assert reuse_stopped is guarded
                if guarded:
                    assert sent==[first]
                    network = status=='lost' or (node and status in REDIRECTS)
                    assert outcome==('network' if network else 'ok' if status==200 else status)
                else:
                    assert sent==[first,[method,'/gateway/v1/files/unrelated','0']]
                    assert outcome=='ok'
                count += 1
    return count


if __name__=='__main__':
    files = json.loads((HERE/'files.json').read_bytes())
    assert set(files)=={'write_client.'+ext for ext in ('py','mjs','d.mts')}
    for name,digest in files.items():
        assert hashlib.sha256((SOURCE/name).read_bytes()).hexdigest()==digest
    data = json.loads(gzip.decompress((HERE/'results.json.gz').read_bytes()))
    assert check_clients(data['base'],False)==120
    assert check_clients(data['isolated'],True)==630
    assert check_clients(data['batch'],True,batch=True)==90
    clones = data['initial_clone_failure'].lower().splitlines()
    assert sorted(clones)==sorted(sdk+' request hook lost: true 3' for sdk in VERSIONS)
    logs = data['logs']
    assert 'Ran 7 tests' in logs['test_write_client.py.log']
    assert logs['test_write_client.py.log'].rstrip().endswith('OK')
    assert all(line in logs['test_write_client.mjs.log'].splitlines() for line in (
        '# tests 6','# pass 6','# fail 0','# cancelled 0','# skipped 0'))
    assert logs['types.log'].strip()=='Version 5.9.3'
    print('Verified 120 repeated writes, 720 one-attempt SDK cases, 13 unit tests and client identities.')
