"""Validate page decisions against recorded requests and the tested independent readers."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'.git').exists())
EVIDENCE = ROOT/'docs/evidence'
sys.path.insert(0, str(HERE))
from cases import cases


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def verify():
    prior = read(EVIDENCE/'serve-reasoning-receipt-20261217/readback.json')
    now = read(HERE/'readback.json')
    assert (HERE/'base.txt').read_text().strip() == '7a3891a97164bcea6a368044b1d682bab4f529ba'
    assert prior['final_archive_sha256'] == now['previous_archive_sha256']
    assert now['final_archive_sha256'] == '88881f8f77fec7e25992ce432cfbb13013fe93ddf2c979109a6922cabeb14220'
    assert now['files'].keys() == prior['files'].keys() and len(now['files']) == 8
    changed = {p for p,h in now['files'].items() if prior['files'][p] != h}
    assert changed == set(now['changed']) == {'tools/examples/chat_client.py','tools/examples/js/chat_client.mjs'}
    for p,h in now['files'].items():
        assert sha256((ROOT/p).read_bytes()).hexdigest() == h
    data = read(HERE/'checks.json.gz')
    lease = data['contract_lease']
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    nvml = lease['nvml_session']
    assert nvml['status']=='OK' and nvml['queries']==nvml['completed_queries'] and nvml['worker_reaped']
    targets = {cmd[-1] for cmd in data['commands']}
    assert len(targets)==9 and '--check-semantics' in targets
    counts = {'examples-test_chat_client.py':128, 'serve_chat_storage-test_contract.py':30,
              'serve_protocol-test_stored_history.py':19, 'serve_protocol-test_file_inputs.py':4,
              'serve_protocol-test_client_receipts.py':23, 'serve_protocol-test_bridge.py':16,
              'serve_protocol-test_chat_audio.py':9}
    for suite,n in counts.items():
        log = data['logs']['check-'+suite+'.log']
        assert re.search(r'Ran '+str(n)+r' tests in .*?s\s+OK\s*$',log)
    js = data['logs']['check-js-test_chat_client.mjs.log']
    assert '# tests 132' in js and '# pass 132' in js and '# skipped 0' in js
    assert 'shrinks only the refused page' in js
    assert 'test_shrink_only_the_refused_message_get' in data['logs']['check-examples-test_chat_client.py.log']
    assert len(data['logs'])==9 and not data['logs']['check----check-semantics.log']
    py = {'2.8.1','2.33.0','3.42.1','3.55.1'}
    assert data['defaults']==data['prior']=={v:{k:[dict(order='asc',limit='100')]*3
                                                  for k in ('sync','async')} for v in py}
    original = read(EVIDENCE/'serve-sync-stored-budget-20261217/checks.json.gz')
    assert data['controls']==dict(sync=original['after'], **{'async':original['async']})
    assert data['packaged_controls'].strip()=='3 offline reader results match'
    assert set(data['results']) == {'python-'+v for v in py} | {'python','node-6.34.0','node-7.47.0'}
    simple = cases()
    assert len(simple)==31
    counts = Counter()
    gets = 0
    for sdk,modes in data['results'].items():
        expected = {'stdlib'} if sdk=='python' else {'node'} if sdk.startswith('node-') else {'sync','async'}
        assert set(modes)==expected
        for mode,report in modes.items():
            rows = dict(simple)
            if mode in ('node','async'):
                rows['cancel'] = dict(outcome='cancel',steps=simple['after-tool']['steps'][:3])
            assert set(rows)==set(report)
            for name,case in rows.items():
                row = report[name]
                assert row['outcome']==case['outcome']
                expected_requests = [['GET',step['query']] for step in case['steps']]
                assert row['requests']==expected_requests, (sdk,mode,name)
                counts[row['outcome']]+=1
                gets+=len(expected_requests)
            retry = report['after-tool']['requests']
            assert retry[1][1]['after']==retry[2][1]['after']
            assert [int(r[1]['limit']) for r in retry]==[4,4,1,1]
            assert [int(r[1]['limit']) for r in report['bounded']['requests']]==[100,16,8,4,2,1]
    assert sum(counts.values())==347 and gets==920 and counts['ok']==77 and counts['cancel']==6
    print('Stored Chat: 347 cases, 920 mock GETs, 6 cancellations, 361 tests, defaults preserved')


if __name__=='__main__':
    verify()
