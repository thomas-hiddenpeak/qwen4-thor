"""Verify the MoE shutdown, numerical replay and isolated Thor business run."""
import gzip
import re
import runpy
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent / 'serve-responses-group-20261215'
PREVIOUS = HERE.parent / 'serve-shell-file-citations-20261216'
STAMPS = HERE.parent / 'serve-eval-sampling-memory-20261216'


def read(file, directory=HERE):
    data = (directory / file).read_bytes()
    return json.loads(gzip.decompress(data) if file.endswith('.gz') else data)


def sha(data):
    return sha256(data).hexdigest()


def builds(thor, live):
    publication = read('issued.json', BASE)['publication']
    packages = read('registration/packages.json', BASE)
    registered = read('sources.json.gz', STAMPS)
    assert publication['publication_revision'] == thor['revision'] == live['registered_revision'] == 790
    assert publication['desired'] == thor['registered_state'] == 'STOPPED'
    for role in ('primary', 'fallback'):
        host = thor['roles'][role]
        inc = read(role + '-incremental.json', BASE)
        assert host['manifest'] == publication[role] == packages[role]['manifest_sha256']
        assert host['engine'] == packages[role]['binary'] == inc['engine']
        assert host['protocol'] == packages[role]['protocol'] == inc['after']
        assert host['sources'] == inc['source_manifest'] == sha(registered[role].encode())
    assert live['registered_engine'] == publication['engine']
    assert live['ingress'] == packages['primary']['ingress_sha256']
    assert live['manifest'] == publication['primary']
    previous = read('native.json', PREVIOUS)
    native = read('native.json')
    changed = set(read('unit.json.gz')['code']['sources.list'].splitlines())
    header = 'include/q4t/quant/moe_gemm.h'
    assert native['headers'] == {header: sha((ROOT / header).read_bytes())}
    assert changed == {header, 'src/quant/moe_gemm.cu', 'include/q4t/server/chat_server.h',
                       'src/server/chat_server.cpp'}
    changed.remove(header)
    assert set(native['changed']) == changed | previous['changed'].keys()
    base = json.loads(registered['primary'])
    for k, (old, new) in native['changed'].items():
        assert old == base[k] and sha((ROOT / k).read_bytes()) == new != old
    assert all(native['changed'][k] == value for k, value in previous['changed'].items() if k not in changed)
    assert native['sources'] == len(base) == 1152
    assert native['source_manifest'] == sha(gzip.decompress((HERE / 'sources.json.gz').read_bytes()))
    assert read('sources.json.gz') == base | {k: v[1] for k, v in native['changed'].items()}
    assert native['prior'] == live['registered_engine'] != live['engine'] == native['engine'] != previous['engine']
    assert native['protocol'] == live['protocol'] != previous['protocol']
    assert native['prior_protocol'] == packages['primary']['protocol']
    unit = read('unit.json.gz')
    deps = unit['deps']
    assert deps['checked'] == 631 and set(deps['source']) == native['objects'].keys()
    cuda = {'CMakeFiles/q4t_model.dir/src/model/moe.cu.o',
            'CMakeFiles/q4t_quant.dir/src/quant/moe_decode.cu.o',
            'CMakeFiles/q4t_quant.dir/src/quant/moe_gemm.cu.o'}
    assert set(deps['depfiles']) <= set(deps['source'])
    assert set(deps['source']) - set(deps['depfiles']) == cuda | {
        'CMakeFiles/q4t_server.dir/src/server/' + name + '.cpp.o'
        for name in ('chat_contract', 'chat_storage_options', 'program_shell')}
    assert native['objects'].keys() - previous['objects'].keys() == cuda
    assert len(native['objects']) == 126 and not native['reused']
    build = unit['build']
    assert build['linked']['libq4t_server.a'] == native['server']
    assert set(native['rebuilt']) == {'libq4t_quant.a', 'libq4t_model.a'}
    old = read('primary-linked.json', BASE)['libraries']
    for lib, digest in native['rebuilt'].items():
        assert digest == build['linked'][lib] != old[lib]
    assert native['retained'].keys().isdisjoint(native['rebuilt'])
    assert previous['retained'] == native['retained'] | {k: old[k] for k in native['rebuilt']}
    assert build['test_sources'] == {'entry.cpp': sha(unit['code']['entry.cpp'].encode())} | {
        k: sha((ROOT / 'tests' / k).read_bytes()) for k in
        ['quant_moe_gemm_test.cpp', 'runtime_cleanup_test.cpp', 'server_cuda_quota_test.cpp']}
    assert build['changed'] == {k: pair[1] for k, pair in native['changed'].items()}
    logs = unit['logs']
    cases = logs['list'].splitlines()
    assert len(set(cases)) == len(cases) == 16
    assert all('[PASS] ' + name + '\n' in logs['unit.log'] for name in cases)
    assert '16 tests, 16 passed, 0 failed, 0 skipped' in logs['unit.log']
    ledger = logs['ledger.log'].splitlines()
    assert json.loads(ledger[-2]) == dict(passed=True, tests=26, cuda_linked=False)
    assert len({row for row in ledger if row.startswith('PASS ')}) == 26
    assert not any('warning:' in logs[k] for k in ['native.log', 'test.log'])
    assert len([ln for ln in logs['native.log'].splitlines() if ln.startswith('built ')]) == 126
    assert json.loads(logs['inventory.log'])['errors'] == []
    assert json.loads(logs['inventory.log'])['mutation_checks'] == 41


def lease(thor, data):
    row = read('lease.json')
    nvml = row['nvml_session']
    events, queries, plan, live = (data[k] for k in ('events', 'queries', 'plan', 'result'))
    assert 'Thor' in thor['model'] and thor['arch'] == 'aarch64'
    assert row['status'] == 'COMPLETED' and row['child_returncode'] == 0
    assert row['lease_inherited_by_child'] and row['compute_backend'] == 'nvml'
    assert nvml['status'] == 'OK' and nvml['worker_reaped'] and not row['performance_acceptance']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['monotonic'] - events[0]['monotonic'] == thor['seconds'] < plan['seconds_limit'] == 600
    assert not any(ev.get('conflicts') or ev.get('unreadable_processes') for ev in events)
    assert len(queries) == nvml['completed_queries'] == nvml['queries'] > 0
    assert {q['status'] for q in queries} == {'OK'}
    probe = data['numerical']
    assert plan['numerical_test'] == probe['case'] == 'moe_gemm_routed_forward_matches_reference'
    assert plan['numerical_test_sha256'] == read('unit.json.gz')['build']['sha256']
    observed = {tuple(q['pids']) for q in queries}
    assert live['pid'] != probe['pid']
    assert {(), (live['pid'],)} <= observed <= {(), (live['pid'],), (probe['pid'],)}
    assert (PREVIOUS / 'business.py').read_bytes() == (HERE / 'business.py').read_bytes()
    assert plan['engine'] == live['engine'] and plan['model_starts'] == live['starts'] == 1
    assert plan['requests'] == 12 and plan['generations'] == 2
    assert plan['drivers'] == {k: sha((HERE / k).read_bytes()) for k in ['business.py', 'device.py']}
    assert live['model_exit'] == 0 and live['ports_free'] and live['status'] == 'PASS'
    assert live['protected_unchanged'] and len(live['protected']) == 13
    assert thor['lease_released'] and thor['checks'] == dict(inherited_lease=True, registration_checked=True)
    assert not thor['active_processes_remaining'] and thor['credentials_removed'] and thor['policy_removed']


def numerical(raw):
    case = 'moe_gemm_routed_forward_matches_reference'
    assert f'[PASS] {case}\n1 tests, 1 passed, 0 failed, 0 skipped' in raw
    assert 'allocations=6 bytes=100770816 streams=7 events=7 identical_bytes=40960' in raw
    match = re.search(r'MoE routed forward M=4 k=3 max_abs=(\S+) max_rel=(\S+)', raw)
    assert match and 0 <= float(match[2]) < 0.05


def release(snapshot, baseline):
    old, now = baseline['quota'], snapshot['quota']
    assert old['event'] == now['event'] == 'server_destroyed'
    assert old['enabled'] and now['enabled'] and not old['poisoned'] and not now['poisoned']
    assert old['scope'] == now['scope'] == 'process_requested_cuda_bytes'
    assert not old['physical_ram_limit'] and not now['physical_ram_limit']
    assert old['limit_bytes'] == now['limit_bytes'] > 0
    assert old['entries'] == 6 and old['live_bytes'] == old['charged_bytes'] == 109038336
    for row in (old, now):
        assert 0 < row['peak_bytes'] <= row['limit_bytes']
        assert not any(row[k] for k in ('pending_bytes', 'unknown_bytes', 'contract_failures',
                       'byte_rejections', 'entry_rejections', 'stream_rejections', 'backend_failures'))
    assert now['entries'] == now['live_bytes'] == now['charged_bytes'] == 0
    shutdown, drained, destroyed = snapshot['shutdown']
    assert shutdown == snapshot['trace'][-1]
    assert drained == '[q4t][moe-release] allocations=6 bytes=109038336 streams=7 events=7'
    assert json.loads(destroyed.split('[cuda-quota] ')[1]) == now
    for path in ('direct', 'program'):
        for suffix in ('.json', '-download.wire'):
            assert snapshot['wire'][path + suffix] == baseline['wire'][path + suffix]
        before, after = (json.loads(rec['wire'][path + '-stored.wire']) for rec in (baseline, snapshot))
        if path == 'program':
            assert before['usage'] == after['usage']
            assert before['output'][0]['code'] == after['output'][0]['code']
        else:
            # Retain the failed raw equality comparison. The full native
            # prompt reconstruction below must explain both exact counts.
            assert before['usage'] != after['usage']
            assert before['usage']['output_tokens'] == after['usage']['output_tokens'] == 62
        assert before['id'] != after['id']


def accounting(http, baseline, probe):
    build = probe['build']
    assert build['test_sources'] == {'prompt.cpp': sha(probe['code']['prompt.cpp'].encode())}
    assert build['linked'] == read('unit.json.gz')['build']['linked']
    assert probe['tokenizer'] == '0997f410c57a1f4e53b09e4be8f4a172d90edd9564368fb0847030937229b9f3'
    request = json.loads(http['wire']['direct.json'])
    history = [{'role': 'user', 'content': request['input']}]
    answers = [json.loads(sample['wire']['direct-stored.wire']) for sample in (baseline, http)]
    ids = [item['output'][0]['environment']['container_id'] for item in answers]
    assert len(set(ids)) == 2
    rows = probe['result']
    inputs = [dict(name='initial', request=request, history=history, continuation=False)]
    first = len(rows['initial']['ids'])
    assert first == 462 and not any(key in rows['initial']['prompt'] for key in ids)
    for i, label in enumerate(('previous', 'candidate')):
        for j, owner in enumerate(ids):
            name = label + str(j)
            items = history + deepcopy(answers[i]['output'][:2])
            items[1]['environment']['container_id'] = owner
            inputs.append(dict(name=name, request=request, history=items, continuation=True))
            assert rows[name] == rows['previous' + str(j)]
            assert len(rows[name]['ids']) == 323 + j
            assert rows[name]['prompt'].count(owner) == 1
            assert rows[name]['prompt'] == rows['previous0']['prompt'].replace(ids[0], owner)
        usage = answers[i]['usage']
        assert usage['input_tokens'] == first + len(rows[label + str(i)]['ids'])
        assert usage['total_tokens'] == usage['input_tokens'] + usage['output_tokens']
    assert inputs == probe['inputs']
    assert set(rows) == {item['name'] for item in inputs}


def controls(http, old, log):
    for key in ('charged_bytes', 'live_bytes', 'entries', 'unknown_bytes', 'pending_bytes',
                'contract_failures', 'backend_failures', 'poisoned', 'physical_ram_limit',
                'released', 'sequence', 'request', 'download', 'tolerance', 'contents'):
        copy = deepcopy(http)
        changed = log
        if key == 'released':
            copy['shutdown'][1] = copy['shutdown'][1].replace('streams=7', 'streams=6')
        elif key == 'sequence':
            copy['shutdown'].reverse()
        elif key == 'request':
            copy['wire']['direct.json'] += ' '
        elif key == 'download':
            copy['wire']['program-download.wire'] = 'changed'
        elif key == 'tolerance':
            changed = re.sub(r'max_rel=\S+', 'max_rel=0.05', log)
        elif key == 'contents':
            changed = log.replace('identical_bytes=40960', 'identical_bytes=0')
        else:
            copy['quota'][key] = 1
            copy['shutdown'][-1] = '[q4t][cuda-quota] ' + json.dumps(copy['quota'])
        try:
            numerical(changed)
            release(copy, old)
        except AssertionError:
            continue
        raise AssertionError('Accepted corrupted evidence ' + key)


if __name__ == '__main__':
    data, thor = read('observation.json.gz'), read('thor.json')
    live, http = data['result'], read('http.json.gz')
    baseline = read('http.json.gz', PREVIOUS)
    log = read('unit.json.gz')['logs']['numerical.log']
    builds(thor, live)
    lease(thor, data)
    numerical(log)
    # Apply the exact same endpoint checks to both saved transcripts.
    contract = runpy.run_path(str(PREVIOUS / 'verify.py'))['business']
    contract(read('observation.json.gz', PREVIOUS)['result'], baseline)
    contract(live, http)
    release(http, baseline)
    controls(http, baseline, log)
    probe = read('prompt.json.gz')
    accounting(http, baseline, probe)
    for field in ('prompt', 'ids'):
        clone = deepcopy(probe)
        clone['result']['previous1'][field] = clone['result']['previous0'][field]
        try:
            accounting(http, baseline, clone)
        except AssertionError:
            continue
        raise AssertionError('Missed swapped ' + field)
    print('L2 MoE teardown. 42 host checks, one numerical replay, 12 TLS requests, 17 controls.')
