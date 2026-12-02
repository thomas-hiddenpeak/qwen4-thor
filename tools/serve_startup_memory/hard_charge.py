"""Compare CPU page charges and a GPU-written allocation in one bounded leaf."""
import json
import signal

from tools.serve_recovery import resource_kernel as kernel
from tools.serve_startup_memory import pool_accounting as pool


LIMIT_MIB = 128


def kernel_oom(before, after, exit_code):
    for counters in (before, after):
        pool.integers(counters, ('max', 'oom', 'oom_kill'))
        if 'oom_group_kill' in counters:
            pool.integers(counters, ('oom_group_kill',))
    if ('oom_group_kill' in before) != ('oom_group_kill' in after):
        return False
    kills = after['oom_kill'] - before['oom_kill']
    groups = after.get('oom_group_kill', 0) - before.get('oom_group_kill', 0)
    # The private leaf contains a single verified PID. With group OOM enabled,
    # its victim can be counted once directly and once in the group walk.
    single_victim = (kills, groups) in ((1, 0), (1, 1), (2, 1))
    return (exit_code == -signal.SIGKILL and after['max'] > before['max']
            and after['oom'] > before['oom'] and single_victim)


def anonymous_control(binary, folder, scope):
    fd = scope.fds['service']
    control = {key: int(kernel.read(fd, key)) for key in
               ('memory.max', 'memory.swap.max', 'memory.oom.group')}
    if control != {'memory.max': LIMIT_MIB << 20, 'memory.swap.max': 0,
                   'memory.oom.group': 1} or not scope.empty('service'):
        raise ValueError('anonymous control requires its own empty, bounded service leaf')
    with pool.probe_process(binary, folder, 'anonymous', scope) as proc:
        native = pool.checkpoint(proc, folder, 'baseline')
        if (native['kind'], native['phase'], native['touch'], native['bytes']) != (
                'anonymous', 'baseline', 'context_initialized', pool.PAYLOAD_BYTES):
            raise ValueError('unexpected anonymous allocation or checkpoint')
        before = pool.kernel_sample(scope, proc.pid)
        (folder/'baseline.continue').touch(exist_ok=False)
        exit_code = proc.wait(timeout=30)
    if not scope.empty('service'):
        raise ValueError('the anonymous control left a process behind')
    events = kernel.counters(kernel.read(fd, 'memory.events'))
    return dict(pid=proc.pid, limits=control, payload_bytes=native['bytes'], baseline=before,
                events_after=events, exit_code=exit_code,
                reached_held=(folder/'held.json').exists(),
                device=json.loads((folder/'device.json').read_bytes()))


def compare(control, row):
    limit = control['limits']['memory.max']
    before, after = control['baseline']['events'], control['events_after']
    if (limit != (LIMIT_MIB << 20) or control['limits']['memory.swap.max'] != 0
            or control['limits']['memory.oom.group'] != 1
            or control['payload_bytes'] != pool.PAYLOAD_BYTES
            or control['baseline']['current_bytes'] >= limit
            or control['reached_held'] or not kernel_oom(before, after, control['exit_code'])):
        raise ValueError('the kernel did not enforce the anonymous-memory control')
    if row['mode'] != 'async-retained' or row['device'] != control['device']:
        raise ValueError('the CUDA observation requires the same device and retained pool')
    phases = row['phases']
    baseline = phases['baseline']
    pool.check_native(baseline['native'], row['mode'], 'baseline')
    if len(baseline['samples']) != 2 or any(s['events'] != after for s in baseline['samples']):
        raise ValueError('the CUDA charge boundary has different baseline counters')
    common = dict(memory_max_bytes=limit, anonymous_oom_kills=1)
    if 'exit_code' in row:
        if set(phases) != {'baseline'} or not kernel_oom(after, row['events_after'], row['exit_code']):
            raise ValueError('CUDA exit lacks a matching kernel OOM before the held checkpoint')
        return dict(common, gpu_outcome='kernel_oom_before_held', gpu_oom_kills=1)
    deltas = pool.summarize(row['mode'], phases)
    held = [s['current_bytes'] for s in phases['held']['samples']]
    if (deltas != row['deltas_from_baseline'] or max(held) > limit or
            deltas['held']['pool_used_bytes'] <= limit):
        raise ValueError('the device observations do not establish this charge boundary')
    return dict(common, gpu_outcome='gpu_payload_exceeds_memory_max', gpu_oom_kills=0,
                gpu_written_bytes=deltas['held']['pool_used_bytes'],
                held_memory_current_bytes=held,
                retained_after_free_bytes=deltas['freed']['pool_reserved_bytes'],
                retained_after_trim_bytes=deltas['trimmed']['pool_reserved_bytes'])
