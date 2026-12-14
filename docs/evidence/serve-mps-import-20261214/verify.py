"""Offline check of the direct CUDA exporter, private importer and lease samples."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent / 'serve-inference-contract-release-20261214'
DRIVER = ROOT / 'tools/serve_cuda_quota_integration'
MIB = 1 << 20
ENTRY = 'cuMemImportFromShareableHandle'
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples


def load(name):
    return json.loads((HERE / name).read_bytes())


def read_runs():
    with tarfile.open(HERE / 'runs.tar.gz') as tar:
        return {entry.name: tar.extractfile(entry).read() for entry in tar if entry.isfile()}


def lease(raw, index):
    directory = f'lease-{index:02}/'
    receipt = json.loads(raw[directory + 'exit.json'])
    events = [json.loads(line) for line in raw[directory + 'events.jsonl'].splitlines()]
    samples = [json.loads(line) for line in raw[directory + 'nvml-queries.jsonl'].splitlines()]
    assert receipt['status'] == 'COMPLETED' and receipt['child_returncode'] == 0
    assert receipt['compute_backend'] == 'nvml' and receipt['lease_inherited_by_child']
    verify_lease_samples(receipt, samples)
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    polls = [e for e in events if e['event'] in ('preflight', 'monitor')]
    assert len(samples) == len(polls) > 0 and not samples[0]['pids']
    assert not any(e['conflicts'] for e in polls)
    return [(e['monotonic'], row) for e, row in zip(polls, samples, strict=True)]


def check_import(case, diagnostic):
    limit = case['limit_mib']
    owner, client = (case['clients'][k] for k in ('owner', 'consumer'))
    assert case['control_readback'] == f'{limit}M'
    assert len({case['daemon'], case['server'], owner['pid'], client['pid']}) == 4
    assert not case['remaining_mps'] and case['cleanup']['kernel_echild']
    assert case['cleanup']['root_exit_code'] == 0
    for mode, process in enumerate([owner, client]):
        assert process['exit'] == 0
        assert process['ready'].split()[:3] == ['ready', str(process['pid']), str(mode)]
    quota = int(client['ready'].split()[3])
    assert 16 * MIB < quota < limit * MIB and (quota < 128 * MIB) == (limit == 256)
    sizes = (128, 128, 128, 128, 16) if diagnostic else (16, 128, 16)
    for i, (mib, original, actual) in enumerate(zip(sizes, owner['lines'], client['lines'], strict=True)):
        size = mib * MIB
        drop = diagnostic and i == 0
        denied = size > quota
        tag = 'N' if drop or denied else 'Y'
        assert original.split()[:5] == ['sample', str(size), 'access', '0', tag]
        if drop:
            assert actual == f'discard {size} {quota} {quota}'
            continue
        stage, code, held = ('import', 2, quota) if denied else ('access', 0, quota - size)
        assert actual == f'sample {size} {stage} {code} {tag} {quota} {held} {held} {held} {quota}'
    return quota


def observations(case, polls):
    labels = ['baseline', 'discard', 'import_1', 'import_2', 'import_3', 'small',
              'client_exit', 'server_exit']
    rows = case['checkpoints']
    assert [r['label'] for r in rows] == labels
    client = case['clients']['consumer']['pid']
    owner = case['clients']['owner']['pid']
    times, counters = [], []
    for i, row in enumerate(rows):
        start, end = row['begin'], row['end']
        assert start < end and (i == 0 or rows[i-1]['end'] < start)
        # The lease writes one event after each query. Keep all readings,
        # including the first lagging update in the third import interval.
        snapshots = [{p['pid']: p['used_bytes'] for p in s['process_memory']}
                     for t, s in polls if start < t - s['seconds'] <= t < end]
        assert snapshots
        expected = {owner}
        if i < 7:
            expected.add(case['server'])
        if i < 6:
            expected.add(client)
            assert row['fds'] == rows[0]['fds']
        assert all(set(p) == expected for p in snapshots)
        counters.append([p.get(client) for p in snapshots])
        times.append(row['free_bytes'] - row['meminfo_kib']['MemFree'] * 1024)
    assert counters[0][0] > 0 and counters[-1][-1] is counters[-2][-1] is None
    observed = [(values[-1] - counters[0][0]) for values in counters[:6]]
    change = [times[0] - v for v in times[:6]]
    target = [0, 0, 128, 256, 384, 384] if case['limit_mib'] == 256 else [0] * 6
    assert change == observed == [m * MIB for m in target]
    return dict(limit_mib=case['limit_mib'], client_used_bytes=counters,
                change_mib=target, direct_free_minus_memfree_bytes=times)


def audit_programs(raw, audit):
    packages = load(ISSUED / 'registration/packages.json')
    for role in ['primary', 'fallback', 'initial', 'diagnostic']:
        record = audit['primary_program_audit'][role]
        names = {line.split()[7].split('@')[0] for line in raw[role + '.dynsym'].decode().splitlines()
                 if ' UND ' in line and len(line.split()) >= 8}
        assert len(names) == record['undefined']
        assert (ENTRY in names) == record['vmm_import'] == (role in ('initial', 'diagnostic'))
        if role in packages:
            assert record['binary'] == packages[role]['binary'] and 'cudaMalloc' in names
    scan = audit['source_scan']
    assert scan['term'] == ENTRY and scan['matches'] == []
    assert set(scan['trees']) == {'include', 'src', 'dataflow-engine'}
    for name, tree in scan['trees'].items():
        actual = subprocess.check_output(['git', 'rev-parse', 'HEAD:' + name], cwd=ROOT, text=True)
        assert actual.strip() == tree
    result = subprocess.run(['git', 'grep', '-lF', ENTRY, 'HEAD', '--', *scan['trees']],
                            capture_output=True, cwd=ROOT)
    assert result.returncode == 1 and not result.stdout and not result.stderr
    # These older, traced HTTP runs supplement the static audit, but have
    # different ELF identities. Only their exercised text path was measured.
    with tarfile.open(HERE.parent / 'serve-mps-aggregate-20261213/runs.tar.gz') as tar:
        for name in ('business-01', 'business-02'):
            pid = json.load(tar.extractfile(name + '/business.json'))['pid']
            lines = tar.extractfile(f'{name}/callbacks/{pid}.txt').read().decode().splitlines()
            assert lines[1] == f'coverage {pid} 127 0' and f'driver {ENTRY} 0 0' in lines


def evaluate(raw, audit):
    assert load(ISSUED / 'issued.json')['publication']['publication_revision'] == 782
    assert audit['registered_revision'] == 782 and audit['lease_reacquired']
    assert not audit['controller_pids'] and not audit['models'] and not audit['customer_requests']
    assert raw['lease-02/exit.json'] == (HERE / 'lease.json').read_bytes()
    readings = []
    for index, name in enumerate(('initial', 'diagnostic'), 1):
        polls = lease(raw, index)
        record = json.loads(raw[f'probe-{index:02}/result.json'])
        assert record['probe'] == audit['primary_program_audit'][name]['binary']
        for field, file in [('source', 'vmm_import.cpp'), ('driver', 'vmm_import.py')]:
            source = raw['initial/' + file] if index == 1 else (DRIVER / file).read_bytes()
            assert sha256(source).hexdigest() == record[field]
        assert record['revision'] == 782 and record['status'] == 'observed'
        assert not record['remaining_mps'] and record['model_starts'] == 0
        assert record['protected_unchanged'] and len(record['protected']) == 13
        assert record['protected'] == audit['protected_sha256']
        cases = record['measurements']
        assert [r['limit_mib'] for r in cases] == [256, 512]
        quotas = [check_import(case, index == 2) for case in cases]
        assert quotas[1] - quotas[0] == 256 * MIB
        if index == 2:
            readings = [observations(case, polls) for case in cases]
    a, b = [r['direct_free_minus_memfree_bytes'] for r in readings]
    assert a[:2] == b[:2] and a[6:] == b[6:]
    return readings


def mutations(raw, audit):
    key = 'probe-02/result.json'
    for change in (
        lambda r: r['clients']['consumer']['lines'].pop(),
        lambda r: r['checkpoints'][4].update(free_bytes=r['checkpoints'][0]['free_bytes']),
        lambda r: r['checkpoints'][2]['fds']['consumer'].update(other=500),
        lambda r: r['cleanup'].update(kernel_echild=False),
        lambda r: r['clients']['consumer'].update(pid=1),
        lambda r: r['checkpoints'].pop(1),
    ):
        record = json.loads(raw[key])
        change(record['measurements'][0])
        try:
            evaluate({**raw, key: json.dumps(record).encode()}, audit)
        except (AssertionError, ValueError):
            continue
        raise AssertionError('Accepted modified observation')


if __name__ == '__main__':
    assert __debug__
    raw, audit = read_runs(), load('audit.json')
    assert audit['artifact_sha256'] == {k: sha256(v).hexdigest() for k, v in raw.items()}
    audit_programs(raw, audit)
    assert evaluate(raw, audit) == load('observations.json')
    mutations(raw, audit)
    print('Verified two strict leases, both controls, three retained increments and six mutations.')
