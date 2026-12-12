"""Recheck the actual streamed child, committed write, recovery and cancellation."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent

def read(name):
    return json.loads((HERE/name).read_bytes())

def events(raw):
    rows=[]
    for block in raw.replace('\r\n','\n').split('\n\n'):
        if not block.strip() or block.startswith(':'):continue
        tag,body=block.splitlines()
        assert body.startswith('data: ')
        entry=json.loads(body[6:])
        assert tag=='event: '+entry['type'] and entry['sequence_number']==len(rows)
        rows.append(entry)
    assert rows[-1]['type']=='response.completed'
    return rows

def load(name, n):
    r=read(name+'.json'); lease=read(name+'-lease.json')
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0 and lease['nvml_session']['worker_reaped']
    assert r['status']=='PASSED' and r['before']==r['after'] and r['before']['desired']=='STOPPED'
    assert len(r['before']['hashes'])==6 and r['exit_code']==0 and r['ports_free'] and r['starts']==1
    data=json.loads(gzip.decompress((HERE/(name+'-wire.json.gz')).read_bytes()))
    seen=r['business']['requests']; assert len(data)==len(seen)==n
    for item in seen:
        raw=data[item['name']]
        assert hashlib.sha256(raw.encode()).hexdigest()==item['sha256'] and '"domain_secrets"' not in raw
    return r,r['business'],data

def verify():
    initial,job,wire=load('execution',9)
    again,restore,recovered=load('recovery',6)
    assert initial['engine']==again['engine'] and initial['protocol']==again['protocol']
    assert len({initial['pid'],again['pid']})==2
    stream=events(wire['initial'])
    assert stream==events(wire['replay'])==events(recovered['replay'])
    assert recovered['stored']==wire['stored']
    value=stream[-1]['response']; assert value==json.loads(wire['stored'])
    def single(items,t):
        item,=[i for i in items if i['type']==t];return item
    child=single(value['output'],'code_interpreter_call')
    invocation=single(value['output'],'program');outcome=single(value['output'],'program_output')
    assert child['id']==job['call'] and child['id'].startswith('ci_p_')
    assert child['container_id']==job['container'] and not {'call_id','caller'}.intersection(child)
    assert child['status']=='completed' and child['outputs'][0]['logs'].strip()==job['proof']==outcome['result']
    assert invocation['call_id']==outcome['call_id']==job['program'] and wire['count']=='X'
    assert single(value['output'],'message')['content'][0]['text'].strip()==job['proof']
    assert job['response']==restore['previous_response']==value['id']
    assert json.loads(wire['foreign'])['error']['code']=='object_not_found'
    following=events(wire['resume'])[-1]['response']
    assert following['id']==job['resume'] and single(following['output'],'code_interpreter_call')==child
    assert single(following['output'],'program_output')==outcome
    assert job['generated_responses']==2 and restore['generated_responses']==1 and job['committed_counter']=='X'
    assert restore['worker_pid']>0 and restore['receipt_state']=='interrupted' and restore['worker_reaped']
    assert restore['uncommitted_file_absent']
    assert json.loads(recovered['cancelled'])['status']==json.loads(recovered['cancel'])['status']=='cancelled'
    assert json.loads(recovered['cancelled'])['id']==json.loads(recovered['background'])['id']==restore['pending']
    paths={i['path'] for i in json.loads(recovered['files'])['data']}
    assert {'/mnt/data/release.txt','/mnt/data/count'}<=paths and '/mnt/data/cancel-probe.txt' not in paths
    sdk=read('sdk.json')
    assert sdk['python']['version']=='3.55.1' and sdk['node']['version']=='7.47.0'
    for v in sdk.values():
        assert (v['child'],v['id'],v['frames'],v['answer'])==(child['id'],value['id'],len(stream),job['proof'])
    cases=(HERE/'cases.txt').read_text().splitlines()
    assert len(cases)==len(set(cases))==8
    for filename in ('minimal.txt','installed.txt'):
        lines=(HERE/filename).read_text().splitlines()
        assert lines[-1]=='8 tests, 8 passed, 0 failed, 0 skipped' and set(lines[:-1])=={'[PASS] '+case for case in cases}
    print('Verified 15 native requests, 2 independent starts, program-prefix replay, worker cancellation and two SDKs.')

if __name__=='__main__':verify()
