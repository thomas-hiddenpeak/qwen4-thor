"""Verify creation headers, first-read guards, SDK replay and cleanup without a model."""
import gzip
import re
import sys
from urllib.parse import parse_qsl, urlsplit
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-chat-history-guard-20261217'


def read(key, folder=HERE):
    data = (folder/key).read_bytes()
    return json.loads(gzip.decompress(data) if key.endswith('.gz') else data)


def service(data):
    live, events, queries = data['after'], data['events'], data['queries']
    pub = read('issued.json', HERE.parent/'serve-combined-delivery-20261217')['publication']
    record, lease = read('thor.json'), read('lease.json')
    assert record['arch']=='aarch64' and 'Thor' in record['model']
    assert record['registered_state']==pub['desired']=='STOPPED' and record['revision']==794
    assert live['manifest']==pub['primary'] and live['registered_engine']==pub['engine']
    assert live['protected_unchanged'] and len(live['protected'])==pub['protected_files']==13
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    assert lease['compute_backend']=='nvml' and lease['nvml_session']['status']=='OK'
    assert lease['nvml_session']['worker_reaped']
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert events[-1]['monotonic']-events[0]['monotonic']==record['seconds']<300
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert len(queries)==lease['nvml_session']['completed_queries']==45
    assert all(q['status']=='OK' and q['pids'] in ([], [live['pid']]) for q in queries)
    assert record['lease_released']
    assert record['credentials_removed'] and record['policy_removed'] and not record['active_processes_remaining']
    assert live['status']=='PASS' and live['model_exit']==0 and live['ports_free'] and live['starts']==1
    assert sum('released=1 outcome=success' in line for line in live['trace'])==5
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota = json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))


def build(live):
    old, new = read('native.json', PRIOR), read('native.json')
    assert old['engine'] == new['prior'] != new['engine'] == live['engine']
    assert old['protocol'] == new['prior_protocol'] != new['protocol'] == live['protocol']
    assert old['server'] == new['prior_server'] != new['server']
    assert old['retained'] | {'libq4t_server.a':old['server']} == new['retained']
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    before, after = read('sources.json.gz', PRIOR), read('sources.json.gz')
    changed = {'src/server/'+s+'.cpp' for s in ('chat_http','chat_storage','http_response','chat_generation','chat_capabilities')}
    changed.add('include/q4t/server/chat_storage.h')
    assert len(after)==1157 and before.keys()==after.keys()
    assert {k for k in before if before[k]!=after[k]}==changed
    assert new['changed']=={k:[before[k],after[k]] for k in changed}
    assert len(new['objects'])==18 and 'CMakeFiles/q4t.dir/src/main.cpp.o' in new['objects']
    for name in changed:
        assert sha256((ROOT/name).read_bytes()).hexdigest()==after[name]
        if name.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+name+'.o' in new['objects']
    ingress = read('ingress.json.gz')
    assert live['ingress']==ingress['binary']!=ingress['prior']
    assert ingress == read('ingress.json.gz', PRIOR)
    assert len(ingress['objects'])==22
    files={k:v for r in ingress['objects'].values() for k,v in r['inputs'].items()}
    assert len(files)==91 and 'src/service/ingress_transport.cpp' in files
    assert all(sha256((ROOT/k).read_bytes()).hexdigest()==v for k,v in files.items())
    unit = read('unit.json.gz')
    logs = unit['logs']
    linked = read('unit.json.gz',PRIOR)['units-link']['linked']
    link = unit['units-link']
    assert link['engine']==new['engine'] and link['manifest']==new['source_manifest']
    assert link['linked']==linked|{'libq4t_server.a':new['server']}
    assert 'units '+link['binary'] in logs['link-units.log']
    for name,pin in link['inputs'].items():
        assert sha256(((ROOT if '/' in name else HERE)/name).read_bytes()).hexdigest()==pin
    before = unit['before_format']
    assert before['links']['inputs']==link['inputs']
    assert set(unit['tests']) <= set(before['tests'])
    for phase,size in ((unit,16),(before,45)):
        log = phase['logs']['unit.log']
        assert f'{size} passed, 0 failed, 0 skipped' in log
        assert len(set(phase['tests']))==size and all('[PASS] '+k in log for k in phase['tests'])
        assert 'chat_creation_history_header_never_substitutes_for_commit' in phase['tests']
        assert 'chat_creation_history_is_bound_before_first_read' in phase['tests']


def business(live):
    wire = read('wire.json.gz')
    rows = read('requests.json.gz')
    assert rows==live['business']['requests'] and live['business']['status']=='PASS'
    req = {row['name']:row for row in rows}
    assert len(rows)==len(req)==20
    def body(name):
        return json.loads(wire[name+'.wire'])
    def request(name):
        return json.loads(wire[name+'.request'])
    assert not any(k in str(wire) for k in ('Bearer ', 'gateway_token', 'cancel_token','chatop_', 'PRIVATE KEY'))
    caps = body('capabilities')
    assert caps['protocol_source_sha256']==live['protocol']
    policy = caps['stored_chat']['history']
    assert policy['header']=='X-Q4T-Chat-History' and policy['query']=='q4t_history_id'
    assert policy['create'] and policy['keyed_replay'] and not policy['sse_header_confirms_commit']
    tags = {k:req['create-'+k]['history'][0] for k in 'abcd'}
    assert len(set(tags.values()))==4 and all(re.fullmatch('[a-f0-9]{32}',v) for v in tags.values())
    assert request('create-a')==request('create-b')
    assert req['create-a']['request_digest']==req['create-b']['request_digest']
    assert req['create-a']['keyed']=='a' and req['create-b']['keyed']=='b'
    assert [r['name'] for r in rows if r['method']=='GET'][1]=='stale-first-detail'
    errors = {'stale-first-detail':(409,'stored_chat_history_changed'),
              'stale-key':(409,'stored_write_outcome_unknown'),'foreign':(404,'object_not_found')}
    assert req['foreign']['tenant']=='beta' and req['stale-key']['keyed']=='a'
    assert req['stale-first-detail']['path'].endswith('?q4t_history_id='+tags['a'])
    assert req['foreign']['path'].endswith('?q4t_history_id='+tags['b'])
    assert not request('transient')['store'] and req['create-d']['keyed'] is None
    for name,row in req.items():
        raw = wire[name+'.wire']
        assert len(raw.encode())==row['bytes']
        if row['transfer']:
            assert row['transfer']=='chunked' and row['length'] is None
        else:
            assert int(row['length'])==row['bytes']
        if name in errors:
            status,code = errors[name]
            assert row['status']==status and body(name)['error']['code']==code and not row['history']
            if status==409:assert row['retry']==['false']
            continue
        assert row['status']==200
        if name.startswith(('create-','lookup-','detail-','messages-')):
            tag = tags[name[-1]]
            assert row['history']==[tag] and tag not in raw
            if row['method']=='GET':assert row['path'].endswith('?q4t_history_id='+tag)
        else:
            assert not row['history']
        if row['method']=='DELETE':
            assert row['path'].endswith('?q4t_history_id='+tags[name[-1]]) and body(name)['deleted']
    for side in 'ac':
        assert request('lookup-'+side)==dict(request('create-'+side),q4t_replay_only=True)
        assert req['lookup-'+side]['keyed']==side
    assert body('create-a')==body('lookup-a') and body('create-b')==body('detail-b')
    for side in 'bc':
        assert [{k:m[k] for k in ('role','content')} for m in body('messages-'+side)['data']]==request('create-'+side)['messages']
    assert request('create-c')['n']==2
    for name in ('create-c','lookup-c','create-d'):
        assert req[name]['media']=='text/event-stream'
        frames = [line[6:] for line in wire[name+'.wire'].splitlines() if line.startswith('data: ')]
        assert frames[-1]=='[DONE]' and frames.count('[DONE]')==1
        events = [json.loads(s) for s in frames[:-1]]
        detail = body('detail-'+name[-1])
        assert events[-1]['usage']==detail['usage'] and detail['usage']['completion_tokens']>0
        assert all(e['id']==detail['id'] for e in events)
        for ix,c in enumerate(detail['choices']):
            parts = [v for event in events for v in event['choices'] if v['index']==ix]
            assert [v['finish_reason'] for v in parts if v.get('finish_reason')]==['stop']
            assert ''.join(v['delta'].get('content') or '' for v in parts)==c['message']['content']
    for name in ('create-a','create-b','detail-c','detail-d','transient'):
        assert all(c['finish_reason']=='stop' and c['message']['content'].strip()=='42' for c in body(name)['choices'])
    return req


def clients(req):
    meta = read('readback.json')
    prior = read('readback.json', HERE.parent/'serve-stored-turn-inputs-20261217')
    assert prior['final_archive_sha256'] == meta['previous_archive_sha256'] != meta['final_archive_sha256']
    assert prior['files'].keys() == meta['files'].keys() and len(meta['files']) == 8
    assert set(meta['changed']) == {p for p,v in meta['files'].items() if prior['files'][p] != v} == {
        'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs'}
    for p, digest in meta['files'].items():
        assert sha256((ROOT/p).read_bytes()).hexdigest() == digest
    data = read('clients.json.gz')
    logs = data['logs']
    assert len(data['commands']) == len(logs) == 13
    total = 0
    for cmd in data['commands']:
        path = Path(cmd[-1])
        log = logs[f'check-{path.parent.name}-{path.name}.log']
        if path.suffix == '.py':
            assert log.rstrip().endswith('OK')
            total += int(re.search(r'^Ran (\d+) tests ',log,re.M)[1])
        elif path.suffix == '.mjs':
            assert all('# '+s+' 0' in log for s in ('skipped','fail','cancelled','todo'))
            total += int(re.search(r'^# pass (\d+)',log,re.M)[1])
        elif path.name == '--self-check':
            audit = json.loads(log)
            assert audit['inventory_current'] and not audit['errors'] and audit['mutation_checks'] == 41
        else:
            assert path.name == '--check' and not log
    assert total == 448
    versions = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1',
                'node-6.34.0','node-7.47.0','standalone'}
    assert set(data['results'])==versions
    for values in data['results'].values():
        assert values['calls']==['create-a','lookup-a','create-b','detail-b','messages-b',
                                 'create-c','detail-c','messages-c','lookup-c','create-d']
        assert values['history']=={k:req[k]['history'][0] for k in values['calls'] if k.startswith(('create-','lookup-'))}
    print(total, 'contract checks,', len(versions), 'clients, 70 offline requests')


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Assertions required')
    data = read('observation.json.gz')
    service(data)
    live = data['after']
    build(live)
    clients(business(live))
    print('Thor, 1 start, 20 TLS requests, 5 generations, 4 distinct histories, 2 stale conflicts, clean stop')
