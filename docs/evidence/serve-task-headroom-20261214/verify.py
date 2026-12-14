"""Check the Thor records offline without entering a cgroup or stopping a model."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path.insert(0, str(root))
from tools.serve_recovery import ledger, resource_client


def read(path):
    return json.loads((here / path).read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check_trace(path, counts, events):
    host = read(path)
    assert host['arch'] == 'aarch64' and 'Thor' in host['model']
    assert host['model_starts'] == host['gpu_actions'] == 0
    assert host['removed'] and host['uid'] > 0 and host['limit'] == 16
    samples = host['samples']
    assert [s['memcg']['pids.current'] for s in samples] == counts
    assert [s['pids_events']['max'] for s in samples] == events
    assert len({s['binding_sha256'] for s in samples}) == 1
    times = [s['sampled_monotonic_ns'] for s in samples]
    assert times == sorted(set(times))
    for row in samples:
        resource_client.validate(row)
        assert not any(row['memory_events'].values())
        assert row['memcg']['memory.current'] + (10 << 20) < row['high_bytes']
    if 'binding' in host:
        assert host['joined'] == 15
        binding = resource_client.validate_binding(host['binding'])
        assert ledger.digest(binding) == samples[0]['binding_sha256']
        service = binding['publication']['record']['policy']['service']
        assert service['pids_max'] == 16 and service['memory_max_bytes'] == 64 << 20
    else:
        assert host['reaped'] == 15 and host['refused'] == 11


def check_handoff(prefix, trace, current, denies):
    for role in ('original', 'candidate'):
        record = read(prefix + role + '.json')
        new = role == 'candidate'
        assert record['trace_sha256'] == digest(here / trace)
        assert record['role'] == role and record['arch'] == 'aarch64' and record['cleaned']
        assert record['controller_sha256'] == (
            digest(root / 'tools/serve_recovery/profile_controller.py') if new else
            'a6dbf5a4d2b7d57f35fff28ae7a445ce38a9378c4797cd6c043153a372acf18e')
        assert record['indices'] == ([1, 2, 3] if prefix else [0, 1, 2, 3])
        assert record['limit'] == 16 and record['prepared_at'] == 521 and record['receipt_at'] == 522
        assert record['planned_at'] == (653 if new else 523)
        assert record['held_polls'] == record['planned_at'] - 522
        assert record['current'] == (current if new else 16)
        assert record['denied'] == (denies if new else 0)
        assert record['intent'] == record['confirmed_id'] and record['charges'] == 2
        assert record['pending_revision'] == 4 and record['final_revision'] == 5
        assert record['gpu_actions'] == record['model_starts'] == 0


def check_plan():
    old = read('../serve-live-worker-memory-20261214/plan.json')
    new = read('plan.json')
    old['source_commit'] = new['source_commit']
    assert new['publication_revision'] == 782
    for role in ('primary', 'fallback'):
        before = old['roles'][role]['files']
        assert len(before) == 203 and len(old['roles'][role]['changes']) == 19
        for name in ('profile_controller.py', 'resource_compat.py'):
            path = 'tools/serve_recovery/' + name
            source = digest(root / path)
            assert before['source/' + path] != source
            before['source/' + path] = source
    assert old == new


def cases(log, count):
    text = (here / log).read_text()
    assert re.search(rf'^Ran {count} tests in .*\n\s*OK\s*\Z', text, re.M)
    assert 'skipped' not in text
    return set(re.findall(r'^test_\w+ \(.*\.(test_\w+)\) .*? ok$', text, re.M))


prior = '../serve-pid-pressure-20261214/kernel.json'
check_trace(prior, [1, 16, 16, 1], [0, 0, 1, 1])
check_trace('kernel.json', [1, 15, 16, 15, 1], [0] * 5)
check_handoff('', prior, 1, 1)
check_handoff('thread-', 'kernel.json', 15, 0)
check_plan()
assert b'FAILED (failures=10)' in gzip.decompress((here / 'before.log.gz').read_bytes())
failed = (here / 'host-before.log').read_text()
names = set(re.findall(r'^test_\w+ \(.*\.(test_\w+)\)', failed, re.M))
assert 'FAILED (failures=4)' in failed
assert cases('host.log', 24) == names and len(names) == 24
for log, n in [('client', 9), ('profiles', 12), ('selection', 26), ('compat', 14)]:
    cases(log + '.log', n)
inventory = read('inventory.log')
assert inventory['inventory_current'] and inventory['errors'] == []
print('Two recorded task traces, four decisions, all 24 host cases, 61 regression cases and both distribution roles verified.')
