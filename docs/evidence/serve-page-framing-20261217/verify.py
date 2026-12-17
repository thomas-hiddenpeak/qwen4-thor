"""Check the complete page and retry decisions, including the original failures."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
PREVIOUS=HERE.parent/'serve-chat-incarnation-20261217'
FILES=HERE.parent/'serve-files-retry-directives-20261217'
ROOT=HERE.parents[2]
sys.path.insert(0,str(HERE))
from cases import cases,files


def load(path):
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix=='.gz' else raw)


def suite_results():
    checks=load(HERE/'checks.json.gz')
    rows=checks['logs']
    assert len(rows)==12 and len(checks['suites'])==11
    assert not rows['check----check-semantics.log']
    assert 'FAILED (failures=5, errors=8)' in rows['check-serve_protocol-test_bridge.py.log']
    lease=checks['initial_lease']
    assert lease['status']=='COMMAND_FAILED' and lease['child_returncode']==1
    assert lease['nvml_session']['status']=='OK' and lease['nvml_session']['worker_reaped']
    counts={'examples-test_chat_client':129,'examples-test_deadline_http':21,
            'serve_chat_storage-test_contract':32,'serve_protocol-test_bridge':16,
            'serve_protocol-test_chat_audio':9,'serve_protocol-test_client_receipts':23,
            'serve_protocol-test_file_inputs':4,'serve_protocol-test_stored_history':19}
    for suite,n in counts.items():
        prefix='fix-' if suite.endswith('test_bridge') else 'check-'
        assert re.search(r'Ran '+str(n)+r' tests in .*?s\s+OK\s*$',rows[prefix+suite+'.py.log'])
    for name,n in [('chat_client',133),('node_transport',4)]:
        js=rows['check-js-test_'+name+'.mjs.log']
        assert '# tests '+str(n) in js and '# pass '+str(n) in js and '# skipped 0' in js and '# fail 0' in js
    assert sum(counts.values())+137==390
    assert len(checks['initial_sdk'])==4 and all('first-chunked' in err for err in checks['initial_sdk'].values())
    assert all(results['page-chunked']['result']=='invalid' for sdk in checks['initial_files'].values()
               for results in sdk.values())
    for name,source in checks['drivers'].items():
        compile(source,name,'exec')


def provenance(data):
    old=load(PREVIOUS/'readback.json')
    new=load(HERE/'readback.json')
    assert (HERE/'base.txt').read_text().strip()=='de6a261cb95eba49e4bd7ed4db36c0beace77622'
    assert old['final_archive_sha256']==new['previous_archive_sha256']
    assert new['final_archive_sha256']=='782f5967924e32189023c23451f5cf59e11d7cb67b2962d02b6284e6a8f4647f'
    assert len(new['files'])==8 and old['files'].keys()==new['files'].keys()
    assert all(sha256((ROOT/k).read_bytes()).hexdigest()==v for k,v in new['files'].items())
    assert {k for k,v in old['files'].items() if v!=new['files'][k]}==set(new['changed'])=={
        'tools/examples/chat_client.py','tools/examples/deadline_http.py',
        'tools/examples/js/chat_client.mjs','tools/examples/js/node_transport.mjs'}
    originals=load(FILES/'change-validation.json')['inputs']|load(PREVIOUS/'change-validation.json')['inputs']
    assert len(data['prior'])==12
    assert all(pin==originals[k] for k,pin in data['prior'].items())


def verify():
    data=load(HERE/'results.json.gz')
    suite_results()
    provenance(data)
    sdks={'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    old=cases(legacy=True)
    expected=cases()
    listings=files()
    assert len(expected)==len(old)==36 and len(listings)==24
    controls=load(FILES/'results.json.gz')['new']
    assert data['history']==load(PREVIOUS/'clients.json.gz')['current']
    assert set(data['files'])==set(controls)==sdks
    after,before=data['after'],data['before']
    assert set(before['chat'])==set(after['chat'])==sdks|{'python'}
    assert set(before['files'])==set(after['files'])==sdks
    totals=Counter()
    for sdk,clients in after['chat'].items():
        modes={'stdlib'} if sdk=='python' else {'node'} if sdk.startswith('node-') else {'sync','async'}
        assert set(clients)==set(before['chat'][sdk])==modes
        for mode,report in clients.items():
            prior=before['chat'][sdk][mode]
            assert set(report)==set(prior)==set(expected)
            for name,case in expected.items():
                for row,fixture in ((prior[name],old[name]),(report[name],case)):
                    assert row['outcome']==fixture['outcome']
                    assert row['requests']==[['GET',s['query']] for s in fixture['steps']]
                assert prior[name]['outcome']=='ok'
                totals['before']+=len(prior[name]['requests'])
                totals['after']+=len(report[name]['requests'])
                totals[report[name]['outcome']]+=1
    for sdk,clients in after['files'].items():
        assert set(clients)==set(before['files'][sdk])==set(controls[sdk]['reports'])
        for mode,report in clients.items():
            prior=before['files'][sdk][mode]
            assert set(report)==set(prior)==set(listings)
            for name,spec in listings.items():
                normal=['8'] if spec['page'] else ['8','4']
                assert prior[name]['trace']==normal and prior[name]['result']=='ok'
                row=report[name]
                wanted='ok' if spec['valid'] else 'invalid' if spec['page'] else '503'
                assert row['result']==wanted and row['trace']==(normal if spec['valid'] else ['8'])
                totals['before']+=len(normal)
                totals['after']+=len(row['trace'])
                totals[wanted]+=1
            earlier=controls[sdk]['reports'][mode]
            rows=data['files'][sdk][mode]
            assert set(rows)==set(earlier)
            for key,row in rows.items():
                assert all(row[k]==earlier[key][k] for k in ('trace','result'))
                if key=='short':
                    assert row['elapsed']>=40
                totals['controls']+=1
    assert totals==dict(before=1284,after=940,ok=212,invalid=256,controls=256,**{'503':168})
    print('636 paired cases, 209 history and 256 retry controls, 390 test executions')


if __name__=='__main__':
    verify()
