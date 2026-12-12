"""Reconcile the actual TLS bytes, command outcomes, six readers and device state."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
read = lambda name: json.loads((HERE/name).read_bytes())
digest = lambda value: hashlib.sha256(value).hexdigest()
wire = json.loads(gzip.decompress((HERE/'wire.json.gz').read_bytes()))
resource = lambda label: json.loads(wire[label])
def events(label):
    rows = []
    for frame in wire[label].replace('\r\n','\n').split('\n\n'):
        if not frame.strip() or frame.startswith(':'): continue
        name, data = frame.splitlines()
        assert name.startswith('event: ') and data.startswith('data: ')
        item = json.loads(data[6:])
        assert item['type']==name[7:]
        rows.append(item)
    return rows

run = read('execution.json')
b = run['business']
lease = read('gpu-lease.json')
assert run['status']=='PASSED' and run['starts']==1 and run['exit_code']==0 and run['ports_free']
assert run['before']==run['after'] and run['after']['desired']=='STOPPED' and run['after']['publication']==764
assert lease['status']=='COMPLETED' and lease['child_returncode']==0 and lease['lease_inherited_by_child']
m = lease['nvml_session']
assert lease['compute_backend']=='nvml' and m['worker_reaped'] and m['completed_queries']==m['queries']>0
assert set(b['requests'])==set(wire)
assert all(digest(wire[n].encode())==h for n,h in b['requests'].items())
cap = resource('capabilities')['responses']['shell']
assert cap['hosted']['allowed_callers']==['direct'] and cap['hosted']['network']=='disabled'
assert cap['local']['executor']=='client' and cap['environments']==['local','container_auto','container_reference']
observed = events('live')
assert [e['sequence_number'] for e in observed]==list(range(len(observed)))
assert observed == events('replay')
assert observed[-1]['type']=='response.completed' and observed[-1]['response']==resource('stored')
response = resource('stored')
assert response['id']==b['stored'] and response['status']=='completed'
call, output, answer = response['output']
assert [i['type'] for i in [call,output,answer]]==['shell_call','shell_call_output','message']
assert call['id'] != output['id'] and call['call_id']==output['call_id']
assert all(i['caller']=={'type':'direct'} and i['status']=='completed' for i in [call,output])
assert call['environment']=={'type':'container_reference','container_id':resource('container')['id']}
assert resource('uploaded')['path']=='/mnt/data/report.txt'
assert output['max_output_length']==call['action']['max_output_length']
token = b['token']
assert token not in json.dumps(call) and token in ''.join(p.get('text','') for p in answer['content'])
row = {'stdout':'START'+token+'\n','stderr':'DIAG','outcome':{'type':'exit','exit_code':7}}
assert output['output']==[row]
new = [e for e in observed if e['type'].startswith('response.shell_call_output_content.')]
delta = [e for e in new if e['type'].endswith('.delta')]
done = [e for e in new if e['type'].endswith('.done')]
assert len(delta)>=2 and len(done)==1 and done[0]['output']==[row]
assert all(e['command_index']==0 and e['output_index']==1 and e['item_id']==output['id'] for e in new)
for field in ('stdout','stderr'):
    assert ''.join(e['delta'].get(field,'') for e in delta)==row[field]
assert delta[0]['delta']=={'stdout':'START'}
cursor = delta[0]['sequence_number']
t = b['event_times_ms']
assert len(t)==len(observed) and t==sorted(t)
assert b['early_to_done_ms']==t[done[0]['sequence_number']]-t[cursor] and b['early_to_done_ms']>=600
assert events('suffix')==observed[cursor+1:] and resource('foreign')['error']
auto = resource('auto')
ac, ao = (next(i for i in auto['output'] if i['type']==k) for k in ('shell_call','shell_call_output'))
assert auto['id']==b['auto'] and auto['status']=='completed' and ao['output'][0]['stdout']=='AUTOWORK'
assert ac['environment']['container_id']!=call['environment']['container_id']
cancel = resource('cancelled')
assert cancel==resource('cancel') and cancel['id']==b['cancelled'] and cancel['status']=='cancelled'
assert next(i for i in cancel['output'] if i['type']=='shell_call_output')['status']=='incomplete'
prefix, replay = events('cancel-prefix'), events('cancel-replay')
assert replay[:len(prefix)]==prefix and prefix[-1]['delta']=={'stdout':'PENDING'}
assert not any(e['type'].endswith('output_content.done') or e['type']=='response.completed' for e in replay)
assert [f['path'] for f in resource('files-after-cancel')['data']]==['/mnt/data/report.txt']
readers=read('readers.json')
assert set(readers)==set(b['readers']) and len(readers)==6
assert all(v['id']==response['id'] and v['events']==new and k.endswith(v['version']) for k,v in readers.items())
asset=read('asset.json')
assert asset['runtime']==asset['second-runtime']
assert asset['runtime']['shell.js']==(ROOT/'src/server/contracts/shell_workspace.sha256').read_text().strip()
for name in ('no-asset','installed'):
    assert '9 tests, 9 passed, 0 failed, 0 skipped' in (HERE/(name+'.txt')).read_text()
assert 'Ok(partial)' in (HERE/'timeout-before.txt').read_text()
coverage = read('coverage.json')
prior_path = HERE.parent/'serve-responses-audio-20261212/coverage.json'
prior = json.loads(prior_path.read_bytes())
assert digest(prior_path.read_bytes())==coverage['prior_sha256']
assert set(coverage['added'])=={e['type'] for e in new}
assert set(prior['remaining_types'])==set(coverage['added']) | set(coverage['unobserved'])
assert len(coverage['unobserved'])==4 and all('image_generation' in t for t in coverage['unobserved'])
assert coverage['declared']==prior['declared_types']==59 and coverage['observed']==prior['direct_types']+2==55
print(f'{len(observed)} live/replayed events, {len(readers)} SDK readers, {b["early_to_done_ms"]:.1f} ms before done, 55/59 event types')
