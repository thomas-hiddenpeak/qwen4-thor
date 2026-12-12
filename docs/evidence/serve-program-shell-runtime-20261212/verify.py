"""Cross-check the two actual native processes, tenant state, SSE bytes and installed SDK readers."""
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import profile_contract, profile_migration
from tools.serve_service import package


def read(name):
    return json.loads((HERE / name).read_bytes())


def archive(name):
    return json.loads(gzip.decompress((HERE / name).read_bytes()))


def frames(raw):
    result = []
    for frame in raw.replace('\r\n', '\n').split('\n\n'):
        if not frame.strip() or frame.startswith(':'):
            continue
        header, data = frame.splitlines()
        assert data.startswith('data: ')
        item = json.loads(data[6:])
        assert header == 'event: ' + item['type']
        result.append(item)
    return result


initial = read('initial-execution.json')
reopen = read('reopen-execution.json')
lease1, lease2 = read('initial-lease.json'), read('reopen-lease.json')
assert initial['status'] == 'INCOMPLETE' and lease1['status'] == 'COMMAND_FAILED'
assert lease1['child_returncode'] == 1 and 'python-2.8.1' in (HERE/'reader-before.txt').read_text()
assert "'dict' object has no attribute 'id'" in (HERE/'reader-before.txt').read_text()
assert reopen['status'] == 'PASSED' and lease2['status'] == 'COMPLETED' and lease2['child_returncode'] == 0
assert initial['pid'] != reopen['pid'] and initial['before'] == reopen['before']
for key in ('protocol','protocol_sources','engine','base_manifest'):
    assert initial[key] == reopen[key]
assert initial['protocol_sources'] == 1139
times = read('timings.json')
for name, run, lease in [('initial',initial,lease1),('reopen',reopen,lease2)]:
    assert run['starts'] == 1 and run['exit_code'] == 0 and run['ports_free']
    assert run['before'] == run['after'] and run['before']['publication'] == 764
    assert run['before']['desired'] == 'STOPPED' and len(run['before']['hashes']) == 6
    session = lease['nvml_session']
    assert session['status'] == 'OK' and session['worker_reaped']
    assert session['completed_queries'] == session['queries'] > 0
    assert lease['finished'] == times[name]['finished']
    assert times[name]['acquired']['event'] == 'lease_acquired'
    assert times[name]['seconds'] == round(lease['finished']['monotonic']-times[name]['acquired']['monotonic'],1)

wire = archive('initial-wire.json.gz')
again = archive('reopen-wire.json.gz')
for label in ('stored','cancelled','replay','cancel-replay'):
    assert wire[label] == again[label]
for label, value in again.items():
    assert hashlib.sha256(value.encode()).hexdigest() == reopen['business']['requests'][label]
assert reopen['business']['generated_responses'] == 0
rows = frames(wire['live'])
assert wire['live'] == wire['replay'] and [r['sequence_number'] for r in rows] == list(range(len(rows)))
stored = json.loads(wire['stored'])
assert rows[-1]['type'] == 'response.completed' and rows[-1]['response'] == stored
program, call, out, answer, message = stored['output']
assert [i['type'] for i in stored['output']] == ['program','shell_call','shell_call_output','program_output','message']
token = answer['result'].strip()
assert re.fullmatch('REL-[0-9A-F]{10}', token) and token not in program['code']
assert any(p.get('text') == token for p in message['content'])
assert call['action']['commands'] == ['printf X >> count.txt; cat report.txt']
assert call['environment'] == {'type':'container_reference','container_id':json.loads(wire['container'])['id']}
assert call['caller'] == out['caller'] == {'type':'program','caller_id':program['call_id']}
assert call['call_id'] == out['call_id'] and answer['call_id'] == program['call_id']
assert out['output'] == [{'stdout':token+'\n','stderr':'','outcome':{'type':'exit','exit_code':0}}]
delta, done = 'response.shell_call_output_content.delta', 'response.shell_call_output_content.done'
content = [e for e in rows if e['type'] in (delta,done)]
assert all(e['item_id']==out['id'] and e['command_index']==0 and e['output_index']==2 for e in content)
assert [e['output'] for e in content if e['type']==done] == [out['output']]
assert ''.join(e['delta'].get('stdout','') for e in content if e['type']==delta) == token+'\n'
cursor = next(e['sequence_number'] for e in content if e['type']==delta)
assert frames(wire['suffix']) == rows[cursor+1:]
auto = json.loads(wire['auto'])
assert auto['status']=='completed' and auto['output'][3]['result']=='AUTO'
assert auto['output'][1]['environment']['container_id']!=call['environment']['container_id']
resumed = json.loads(wire['resumed'])
assert resumed['status']=='completed' and resumed['output'][:2]==[out,answer]
assert all(i['type']!='shell_call' for i in resumed['output']) and wire['count-content']=='X'
assert json.loads(wire['forged'])['error']['code']=='invalid_program_state'
assert json.loads(wire['foreign'])['error']['code']==json.loads(again['foreign'])['error']['code']=='object_not_found'
cancel = json.loads(wire['cancelled'])
assert cancel['id']==json.loads(wire['cancel'])['id']==reopen['business']['cancelled']
assert cancel['status']=='cancelled'
stop = next(i for i in cancel['output'] if i['type']=='shell_call_output')
assert stop['status']=='incomplete' and stop['output']==[]
prefix, interrupted = frames(wire['cancel-prefix']), frames(wire['cancel-replay'])
assert interrupted[:len(prefix)] == prefix and any(e.get('delta',{}).get('stdout')=='PENDING'
    for e in prefix if isinstance(e.get('delta'), dict))
assert not any(e['type'] in (done,'response.completed') for e in interrupted)
assert sorted(f['path'] for f in json.loads(wire['files-after-cancel'])['data'])==['/mnt/data/count.txt','/mnt/data/report.txt']

readers = read('readers.json')
assert sorted(readers) == sorted(reopen['business']['readers']) and len(readers)==6
for label, row in readers.items():
    assert label.endswith(row['version']) and row['count']==len(rows) and row['events']==content
    assert row['id']==stored['id']==reopen['business']['stored'] and row['program']==program['call_id']
tests = read('reader-tests.json')
assert set(tests) == {k for k in readers if k.startswith('python-')}
assert all(re.search(r'Ran 12 tests in [0-9.]+s\s+OK\s*$',log) for log in tests.values())
cases = (HERE/'cases.txt').read_text().splitlines()
assert len(cases)==len(set(cases))==17
for mode in ('installed','minimal'):
    observed=(HERE/(mode+'.txt')).read_text().splitlines()
    assert sorted(x[7:] for x in observed if x.startswith('[PASS] '))==sorted(cases)
    assert observed[-1]=='17 tests, 17 passed, 0 failed, 0 skipped'
assert (HERE/'migration.txt').read_text().rstrip().endswith('OK')
prior_wire = json.loads(gzip.decompress((HERE.parent/'serve-hosted-shell-output-20261212/wire.json.gz').read_bytes()))
old, new = (json.loads(w['capabilities']) for w in (prior_wire,wire))
assert new['protocol_source_sha256']==initial['protocol']
assert all(package.declares_hosted_shell(c) for c in (old,new))
def semantics(capability):
    bounded = profile_contract.capabilities(capability, True)
    del bounded['protocol_source_sha256']  # Per-engine identity recorded above, as in observations().
    return profile_migration.semantic_capabilities(bounded)
a,b = map(semantics,(old,new))
assert a!=b and profile_migration.explicit_extension(a,b) and not profile_migration.explicit_extension(b,a)
print(f'{len(cases)} contracts in each layout, {len(rows)} native SSE events, '
      f'{len(readers)} SDK readers, one committed byte, cancelled files absent, rev764 STOPPED')
