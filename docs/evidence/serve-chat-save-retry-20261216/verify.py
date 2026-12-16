"""Verify the native Chat save error contract and SDK send counts offline."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-chat-save-memory-20261216'
SDKS = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0'}
CODES = {503:'chat_save_memory_exhausted', 409:'object_revision_conflict',
         429:'object_quota_exceeded', 504:'object_commit_unknown', 400:'invalid_request'}


def read(name, base=HERE):
    raw = (base/name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def native():
    original = read('sources.json.gz', PRIOR)
    prior = read('native.json', PRIOR)
    linked = read('unit.json.gz', PRIOR)['build']['linked']
    touched = {'include/q4t/server/chat_storage.h', 'src/server/chat_storage.cpp',
               'src/server/chat_generation.cpp'}
    first = read('host.json.gz')
    final = read('timeout.json.gz')
    for prefix, record, count in [('',first,10), ('final-',final,4)]:
        observation = read(prefix+'thor.json')
        assert observation['arch']=='aarch64' and 'Thor' in observation['model']
        assert observation['model_starts']==0
        objects = observation['objects']
        build = record['build']
        assert objects['before']==prior['source_manifest']
        assert build['linked']==linked and linked['libq4t_server.a']==prior['server']
        assert observation['unit']==build['sha256']
        manifest = prefix+'sources.json.gz'
        current = read(manifest)
        assert len(current)==1155 and current.keys()==original.keys()
        assert sha256(gzip.decompress((HERE/manifest).read_bytes())).hexdigest()==objects['source_manifest']==build['source_manifest']
        if prefix:
            touched.add('src/server/http_response.cpp')
        assert {k:v for k,v in current.items() if v!=original[k]}==objects['delta']
        assert objects['delta'].keys()==touched
        assert all(digest(ROOT/k)==v for k,v in objects['delta'].items())
        assert set(objects['objects'])=={'CMakeFiles/q4t_server.dir/'+p+'.o' for p in touched if p.endswith('.cpp')}
        for name,h in build['test_sources'].items():
            if not prefix and name=='server_http_response_test.cpp':
                assert h==read('change-validation.json',PRIOR)['inputs']['tests/'+name]
                continue
            folder=HERE if name in ('probe.cpp','entry.cpp') else ROOT/(
                'tests' if name.endswith('_test.cpp') else 'src/server')
            assert digest(folder/name)==h
        logs=record['logs']
        assert all('warning:' not in s for s in logs.values())
        tests=logs['timeout.log' if prefix else 'first.log']
        assert set(re.findall(r'^\[PASS\] (\w+)$',tests,re.M))==set(record['targets'])
        assert len(set(record['targets']))==count
        assert f'{count} tests, {count} passed, 0 failed, 0 skipped' in tests
        inventory=json.loads(logs[prefix+'inventory.log'])
        assert inventory['inventory_current'] and inventory['mutation_checks']==41 and not inventory['errors']
        assert not logs[prefix+'semantics.log'] and not logs[prefix+'contract.log']
    assert {'server_http_unknown_write_receipts_suppress_sdk_retries',
            'server_http_error_classification','chat_save_wire_probe',
            'chat_storage_initial_post_retains_error_without_automatic_retry'} == set(final['targets']) <= set(first['targets'])
    assert (ROOT/'src/server/chat_generation.cpp').read_text().count('SendChatStorageError(')==6
    assert all(read('final-thor.json')['objects']['objects'][k]==h
               for k,h in read('thor.json')['objects']['objects'].items())


def inspect(raw, status, after, fixed=False):
    head,body=raw.split('\r\n\r\n')
    start,*fields=head.split('\r\n')
    assert int(start.split()[1])==status
    if status==504:
        reason='Gateway Timeout' if fixed else 'Internal Server Error'
        assert start=='HTTP/1.1 504 '+reason
    h={k.lower():v for k,v in (field.split(': ',1) for field in fields)}
    assert len(h)==len(fields) and h['content-type']=='application/json'
    assert int(h['content-length'])==len(body.encode())
    assert re.fullmatch(r'req-[a-f0-9]{32}',h.pop('x-request-id'))
    assert 'retry-after' not in h
    suppress=status==504 or (after and status!=400)
    assert h.pop('x-should-retry',None)==('false' if suppress else None)
    error=json.loads(body)['error']
    assert error['param']=='store' and error['code']==CODES[status]
    assert error['message'].endswith('completion_id=save-guard-json')
    return h,body


def clients(r, final=False):
    expected = {str(s)+'-'+phase+'-'+flavor
                for s in ([504] if final else CODES)
                for phase in (['after'] if final else ['before','after'])
                for flavor in ('stream','json')}
    assert len(r['clients'])==6 and {c['sdk'] for c in r['clients']}==SDKS
    for c in r['clients']:
        assert len(c['outcomes'])==len(expected) and {o['name'] for o in c['outcomes']}==expected
        for o in c['outcomes']:
            status,phase,_=o['name'].split('-')
            s=int(status)
            assert s==o['status'] and o['code']==CODES[s] and o['param']=='store'
            retried=phase=='before' and s in (503,409,429)
            assert o['attempts']==(['0','1'] if retried else ['0'])
            assert o['retry']==('false' if not retried and s!=400 else None)


def loss(r):
    assert len(r)==6 and {c['sdk'] for c in r}==SDKS
    live=read('observation.json.gz',PRIOR)['after']['business']['wire']
    answer=json.loads(live['json-detail'])['choices'][0]['message']['content']
    assert answer=='42' and json.loads(live['json-absent'])['error']['code']=='object_not_found'
    for client in r:
        assert len(client['rows'])==6
        assert {(x['stream'],x['retries'],x['available']) for x in client['rows']}=={
            (stream,retries,ok) for stream in (False,True) for retries,ok in [(1,True),(0,True),(0,False)]}
        for x in client['rows']:
            posts=[['POST','0']]+([['POST','1']] if x['retries'] else [])
            assert x['requests']==posts+[['GET','0']]
            assert x['outcome']==(answer if x['available'] else None)


def main():
    native()
    raw=read('clients.json.gz')
    final=read('timeout.json.gz')
    for status in CODES:
        key=str(status)+'-after'
        a=inspect(raw['wire'][str(status)+'-before'],status,False)
        assert a==inspect(raw['wire'][key],status,True)
        assert a==inspect(final['wire'][key],status,True,True)
    assert final['wire']['504-after']==final['live']['wire']['504-after']
    clients(raw)
    clients(final['live'],True)
    loss(raw['disconnect'])
    for idx in range(6):
        for field in ('clients','disconnect'):
            bad=deepcopy(raw)
            if field=='clients':
                next(row for row in bad[field][idx]['outcomes']
                     if row['name']=='503-after-json')['attempts'].append('1')
            else:
                next(row for row in bad[field][idx]['rows'] if not row['available'])['outcome']='42'
            try:
                clients(bad) if field=='clients' else loss(bad[field])
            except AssertionError:
                continue
            raise AssertionError('Accepted a replay or falsely recovered answer')
    print('PASS 10 host tests, 4 timeout checks, 120 SDK cases, 12 corrected 504 responses, '
          '36 disconnect cases, 12 negative checks, no model start.')


if __name__=='__main__':
    main()
