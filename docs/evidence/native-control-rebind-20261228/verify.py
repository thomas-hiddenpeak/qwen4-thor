"""Check the component boundary and Thor evidence without device access."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

if not __debug__:
    raise SystemExit('Assertions required')

HERE = Path(__file__).resolve().parent
ADMISSION = HERE.parent / 'native-admission-20261228'
LIVE = HERE.parent / 'native-live-proof-20261228'
PAIR = HERE.parent / 'native-release-pair-20261228'
TRANSITION = HERE.parent / 'native-transition-20261228'


def read(p):
    return json.loads(p.read_bytes())


def pin(p):
    return sha256(p.read_bytes()).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode()


def digest(value):
    return sha256(encode(value)).hexdigest()


def verify_inputs():
    bridge = read(HERE/'binding.json')
    assert bridge['format'] == 'q4t-control-rebinding-review-v1'
    assert bridge['original_baseline_sha256'] == pin(ADMISSION/'baseline.json')
    assert bridge['original_review_sha256'] == pin(LIVE/'review.json')
    assert not bridge['deployment_authorized'] and not bridge['managed_service_accepted']
    old = read(LIVE/'review.json')
    assert bridge['source'] == old['images']
    assert bridge['original_capacity_sha256'] == old['capacity_sha256']
    reviewed = read(TRANSITION/'host.json')['control_build']
    previous = read(PAIR/'host.json')['images']
    expected = deepcopy(old['images'])
    packages = read(ADMISSION/'baseline.json')['packages']
    for role, key in [('primary', 'main'), ('fallback', 'reserve')]:
        files = bridge['files'][role]
        a, b = files['previous'], files['current']
        original = previous[role]
        assert a == {'images.json': digest(original),
                     **original['control']['files'],
                     'engine/q4t': old['images'][role]['engine_sha256'],
                     **{'engine/'+k: v for k, v in old['images']['live_worker_files'].items()}}
        assert a.keys() == b.keys()
        assert sorted(k for k in a if a[k] != b[k]) == files['changed'] == [
            'bin/q4t', 'bin/q4t-cuda-probe', 'bin/q4t-guardian',
            'bin/q4t-resource-enter', 'images.json']
        assert all(b['bin/'+k] == v for k, v in reviewed.items())
        assert packages[key]['ingress'] == b['bin/q4t-ingress']
        current = deepcopy(original)
        current['control']['files'] = {'bin/'+k: v for k, v in reviewed.items()}
        current['dispatcher_sha256'] = reviewed['q4t']
        current['controller_sha256'] = reviewed['q4t-guardian']
        current['control_manifest_sha256'] = digest(current['control'])
        assert digest(current) == b['images.json']
        expected['control_manifest_sha256'] = digest(current['control'])
        expected[role]['images_sha256'] = b['images.json']
        packages[key]['images_sha256'] = b['images.json']
    assert expected == bridge['target']
    assert read(HERE/'baseline.json') == dict(
        format='q4t-native-rebound-baseline-v1', packages=packages,
        binding_sha256=pin(HERE/'binding.json'), deployment_authorized=False)
    review = read(HERE/'review.json')
    assert review == dict(old, images=expected, control_binding_sha256=pin(HERE/'binding.json'),
                          capacity_sha256='063875484dd25013283efbcccf3ac7ff7f94f2820bf895f80cc5d0a5f0904640')
    return expected


def verify():
    expected = verify_inputs()
    host = read(HERE/'host.json')
    assert host['test_only'] and host['base'] == read(HERE/'binding.json')['base']
    assert host['arch'] == 'aarch64' and 'Thor' in host['model']
    assert host['registration'] == 796 and host['desired'] == 'STOPPED'
    assert all(host[k] is False for k in
               ('proposal_installed', 'device_deployed', 'fixture_release_eligible'))
    assert host['transition'] == [
        'PASS registration, replay and selection 0',
        'PASS upgrade with distinct native fallback and exact replay',
        'PASS rollback and return preserved both checkpoints, clients and STOPPED',
        'PASS registration, replay and selection 3']
    assert host['postflight'] == read(TRANSITION/'host.json')['postflight']
    assert len(set(host['assembly_rejections'])) == 47
    for label, count in [('transactions', 27), ('business', 127)]:
        item = host['leases'][label]
        assert item['status'] == 'COMPLETED' and item['samples'] == count
        assert set(item['files']) == {'exit.json', 'events.jsonl', 'nvml-queries.jsonl'}
    checks = read(HERE/'candidates.json')
    assert checks['review'] == pin(HERE/'review.json')
    assert checks['independently_rebuilt'] and checks['files'] == 40
    assert checks['verified_profiles'] == 4 and len(set(checks['rejected'])) == 48
    pair = checks['receipt']
    transition = read(TRANSITION/'host.json')
    driver = HERE.parents[2]/'tests/managed_generation/transition_publication.py'
    binding = dict(manifests=transition['manifests'][:2]+[
        pair[k]['manifest_sha256'] for k in ('primary', 'fallback')],
        dispatcher=transition['control_build']['q4t'], driver=pin(driver),
        candidate_record=pin(HERE/'candidates.json'))
    assert binding == host['transaction_inputs'] and host['previous_candidate_refused']
    assert digest(binding) == host['lease_input_sha256'] == (
        'c1550a0ef84d12a9c6bdf7b8f6f04a09a4e5ae049cd8d756be315b5c2e88b73a')
    raw = b'INPUT '+encode(binding) + ''.join(x+'\n' for x in host['transition']).encode()
    assert sha256(raw).hexdigest() == host['transaction_log_sha256']
    assert pair['forward_sha256'] != pair['reverse_sha256']
    for key in ('model_actions', 'managed_service_accepted', 'deployment_authorized'):
        assert pair[key] is False
    title = HERE.parents[1]/'MODEL.md'
    for role, version in [('primary', '2.8.1'), ('fallback', '2.33.0')]:
        row = host['business'][role]
        assert row['role'] == role and row['sdk'] == version
        issued = read(HERE.parent/'serve-tool-delivery-20261223/device.json')['programs'][role]['primary']
        for key in ('reader_sha256', 'stream_reader_sha256'):
            assert row[key] == issued[key]
        assert row['manifest_sha256'] == pair[role]['manifest_sha256']
        assert pair[role]['images_sha256'] == expected[role]['images_sha256']
        assert row['engine'] == expected[role]['engine_sha256']
        assert row['dispatcher'] == read(TRANSITION/'host.json')['control_build']['q4t']
        assert row['private_test_publication'] and row['service_release_issued'] is False
        assert row['model_starts'] == row['charged'] == 1
        assert row['http_requests'] == 4 and row['model_requests'] == 2
        assert row['answer'] == title.read_text().splitlines()[0]
        assert row['source_sha256'] == pin(title) and row['citation'] == '[docs/MODEL.md:L1-L3]'
        assert row['final_event'] == 'response.completed' and row['events'] == 51
        assert row['foreign_status'] == 404 and row['stored_matches'] and row['reason'] == 'completed'
        assert row['state'] == 'STOPPED' and row['transport'] == 'http'
        assert all(row[k] for k in ('cleanup', 'owned_processes_gone', 'stop_durable',
                                    'ports_free', 'sources_unchanged', 'usage_sealed'))
        ram = row['startup']
        assert ram['state'] == 'admitted' and ram['headroom_bytes'] == 2*2**30
        assert ram['estimate_bytes'] + ram['headroom_bytes'] == ram['required_bytes'] == 120783008684
        assert ram['observed_available_bytes'] >= ram['required_bytes']
        samples = row['admission']
        assert len(samples) == 4 and all(s['available'] >= s['threshold'] == 121319879596
                                         for s in samples)
        assert all(a['ns']+10**9 <= b['ns'] for a, b in zip(samples, samples[1:]))
        quota = row['quota']
        assert quota['peak_bytes'] > 0 and quota['enabled'] and not quota['poisoned']
        assert all(quota[k] == 0 for k in
                   ('charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes', 'entries',
                    'byte_rejections', 'entry_rejections', 'stream_rejections',
                    'contract_failures', 'backend_failures'))


if __name__ == '__main__':
    verify()
    print('PASS control binding, isolated publication and two managed SDK observations')
