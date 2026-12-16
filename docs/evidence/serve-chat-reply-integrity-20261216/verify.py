"""Check the previous and current archive identities and unmodified reply bodies."""
from pathlib import Path
import gzip
import hashlib
import json
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci.client_handoff import FILES


def verify():
    previous = HERE.parent/'serve-discovery-bindings-20261216'
    old = json.loads((previous/'readback.json').read_bytes())
    new = json.loads((HERE/'readback.json').read_bytes())
    assert old['final_archive_sha256']==new['previous_archive_sha256']!=new['final_archive_sha256']
    assert len(FILES)==8 and new['files']=={
        path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest() for path in FILES}
    assert new['changed']==[k for k in FILES if old['files'][k]!=new['files'][k]]==[
        'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs']
    records = json.loads(gzip.decompress((HERE/'comparison.json.gz').read_bytes()))
    before, after = records['before'], records['after']
    assert before['cases']==after['cases']
    rows={r['name']:r for r in after['cases']}
    assert len(rows)==len(after['cases'])==16
    clients={'python','node-6.34.0','node-7.47.0'}
    assert clients==set(before['results'])==set(after['results'])
    for client in clients:
        assert before['results'][client]==dict.fromkeys(rows,True)
        assert set(after['results'][client])==set(rows)
    for mode in ('json','sse','history','cancel'):
        valid=rows[mode+'-complete']
        original='text/event-stream' if mode=='sse' else 'application/json'
        base=[['Content-Type',original+'; charset=utf-8']]
        if mode=='json':
            choice,=json.loads(valid['raw'])['choices']
            assert choice['finish_reason']=='tool_calls'
            assert choice['message']['tool_calls'][0]['function']['name']=='lookup'
        elif mode=='sse':
            assert '"tool_calls"' in valid['raw'] and valid['raw'].endswith('data: [DONE]\n\n')
        elif mode=='cancel':
            assert json.loads(valid['raw'])=={'cancel_requested':True}
        else:
            assert json.loads(valid['raw'])['data'][0]['content']=='q'
        for kind,headers in {'complete':base,'range':base+[['Content-Range','bytes 0-9/2000']],
                             'second-type':base+[['Content-Type','text/plain']],
                             'folded-type':[['Content-Type',base[0][1]+', text/plain']]}.items():
            key=mode+'-'+kind
            row=rows[key]
            assert row['mode']==mode and row['status']==(202 if mode=='cancel' else 200)
            assert row['raw']==valid['raw'] and row['headers']==headers
            for client in clients:
                decision=after['results'][client][key]
                if kind=='complete':
                    assert decision is True
                elif client=='python':
                    assert decision==dict(cancel='unexpected cancel response content type',
                                         history='unexpected stored Chat response').get(
                                             mode,'unexpected response content type')
                else:
                    assert decision==('partial response' if kind=='range' else
                                      'unexpected response content type')
    checks=records['checks']
    for key,n in [('test_chat_client',116),('test_bridge',16),('test_client_receipts',23)]:
        log=checks[key+'.py']
        assert f'Ran {n} tests' in log and log.endswith('\nOK\n')
    for line in ('pass 123','fail 0','skipped 0','cancelled 0'):
        assert '# '+line+'\n' in checks['test_chat_client.mjs']
    assert not checks['--check-semantics']
    print('PASS 278 tests, 8 archive files, 12 valid replies and 36 previously accepted negative cases.')


if __name__=='__main__':
    verify()
