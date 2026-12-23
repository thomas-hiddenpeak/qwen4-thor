"""Measure how Thor charges a managed speech weight allocation during upload."""
import json
import time

from tools.serve_recovery import resource_kernel as kernel
from tools.serve_service import package
from tools.serve_startup_memory import hard_charge, pool_accounting as pool


CASES = tuple((mode, mib) for mode in ('weight-h2d', 'weight-cpu') for mib in (32, 256))
LIMITS = {'memory.max': hard_charge.LIMIT_MIB << 20, 'memory.swap.max': 0, 'memory.oom.group': 1}
PHASES = {'baseline': 'bounded_source_initialized', 'allocated': 'managed_allocation_returned',
          'uploaded': 'all_chunks_written', 'verified': 'gpu_checked_every_weight_word',
          'freed': 'release_returned_success'}


def check_phase(native, mode, name, size):
    if tuple(native.get(k) for k in ('kind', 'phase', 'touch', 'bytes')) != (mode, name, PHASES[name], size):
        raise ValueError('unexpected weight upload checkpoint')
    pool.integers(native, ('cuda_free_bytes', 'cuda_total_bytes'))
    if not 0 < native['cuda_total_bytes'] or native['cuda_free_bytes'] > native['cuda_total_bytes']:
        raise ValueError('inconsistent CUDA memory counters')


def observe(binary, folder, mode, mib, scope):
    if (mode, mib) not in CASES or not scope.empty('service'):
        raise ValueError('unexpected weight mode, size or occupied leaf')
    fd = scope.fds['service']
    limits = {k: int(kernel.read(fd, k)) for k in LIMITS}
    if limits != LIMITS:
        raise ValueError('wrong memory limit for managed weight comparison')
    size = mib << 20
    phases = {}
    with pool.probe_process(binary, folder, mode, scope, str(mib)) as proc:
        row = dict(mode=mode, size_bytes=size, pid=proc.pid, limits=limits, phases=phases)
        for name in PHASES:
            native = pool.checkpoint(proc, folder, name, allow_exit=mib == 256 and name != 'baseline')
            if native is None:
                row.update(missing_phase=name, exit_code=proc.wait(timeout=5))
                break
            check_phase(native, mode, name, size)
            samples = [pool.kernel_sample(scope, proc.pid)]
            time.sleep(.25)
            samples.append(pool.kernel_sample(scope, proc.pid))
            phases[name] = dict(native=native, samples=samples)
            package.save(folder/(name+'-samples.json'), phases[name])
            (folder/(name+'.continue')).touch(exist_ok=False)
        else:
            row.update(exit_code=proc.wait(timeout=10), result=json.loads((folder/'result.json').read_bytes()))
    if not scope.empty('service'):
        raise RuntimeError('weight upload probe still owns the leaf')
    row.update(device=json.loads((folder/'device.json').read_bytes()),
               events_after=kernel.counters(kernel.read(fd, 'memory.events')))
    return row


def summarize(row):
    mode, size = row['mode'], row['size_bytes']
    if (mode, size >> 20) not in CASES or size not in (32 << 20, 256 << 20) or row['limits'] != LIMITS:
        raise ValueError('unexpected weight upload size or limits')
    names = list(PHASES)
    missing = row.get('missing_phase')
    if missing is not None:
        if missing not in names[1:] or size <= LIMITS['memory.max']:
            raise ValueError('under-limit or baseline probe did not finish')
        names = names[:names.index(missing)]
    if set(row['phases']) != set(names):
        raise ValueError('missing weight upload evidence')
    last = 0
    currents = {}
    for name in names:
        phase = row['phases'][name]
        check_phase(phase['native'], mode, name, size)
        samples = phase['samples']
        if len(samples) != 2:
            raise ValueError('two independent kernel readings required')
        for sample in samples:
            pool.integers(sample, ('monotonic_ns','current_bytes','rss_bytes'))
            pool.integers(sample['events'], ('max','oom','oom_kill'))
            if sample['monotonic_ns'] <= last:
                raise ValueError('weight upload samples out of order')
            last = sample['monotonic_ns']
        currents[name] = [s['current_bytes'] for s in samples]
    before = row['phases']['baseline']['samples'][-1]['events']
    after = row['events_after']
    pool.integers(after, ('max','oom','oom_kill'))
    if missing:
        if 'result' in row or not hard_charge.kernel_oom(before, after, row['exit_code']):
            raise ValueError('unverified kernel OOM during managed weight probe')
        outcome = 'kernel_oom_before_' + missing
    else:
        expected = dict(bytes=size, chunk_bytes=4 << 20, verified_words=size//4, mismatches=0, released=True)
        if (row['exit_code'] != 0 or row.get('result') != expected or
                any(after[k] != before[k] for k in ('oom','oom_kill'))):
            raise ValueError('weight validation, release or OOM counters differ')
        outcome = 'gpu_verified_and_released'
    return dict(mode=mode, bytes=size, outcome=outcome, current_bytes=currents,
                oom_kill_delta=after['oom_kill']-before['oom_kill'])


def compare(rows):
    expected = [(mode, mib << 20) for mode, mib in CASES]
    if ([(v['mode'], v['size_bytes']) for v in rows] != expected or
            len({v['pid'] for v in rows}) != len(expected) or
            any(v['device'] != rows[0]['device'] for v in rows) or
            any(rows[0]['device'].get(k) != 1 for k in ('integrated','concurrent_managed_access'))):
        raise ValueError('weight probes must use four processes on the same capable device')
    return [summarize(row) for row in rows]
