"""Compare CPU page charges and a GPU-written allocation in one bounded leaf."""
import json
import signal

from tools.serve_recovery import resource_kernel as kernel
from tools.serve_startup_memory import pool_accounting as pool


LIMIT_MIB = 128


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
    for counters in (before, after):
        pool.integers(counters, ('max', 'oom', 'oom_kill'))
    if (limit != (LIMIT_MIB << 20) or control['limits']['memory.swap.max'] != 0
            or control['limits']['memory.oom.group'] != 1
            or control['payload_bytes'] != pool.PAYLOAD_BYTES
            or control['baseline']['current_bytes'] >= limit
            or control['reached_held'] or control['exit_code'] != -signal.SIGKILL
            or after['max'] <= before['max'] or after['oom'] <= before['oom']
            or after['oom_kill'] != before['oom_kill'] + 1):
        raise ValueError('the kernel did not enforce the anonymous-memory control')
    if row['mode'] != 'async-retained' or row['device'] != control['device']:
        raise ValueError('the CUDA observation requires the same device and retained pool')
    phases = row['phases']
    deltas = pool.summarize(row['mode'], phases)
    held = [s['current_bytes'] for s in phases['held']['samples']]
    if (deltas != row['deltas_from_baseline'] or
            phases['baseline']['samples'][0]['events'] != after or
            max(held) > limit or deltas['held']['pool_used_bytes'] <= limit or
            deltas['freed']['pool_reserved_bytes'] != pool.PAYLOAD_BYTES or
            deltas['trimmed']['pool_reserved_bytes'] != 0):
        raise ValueError('the device observations do not establish this charge boundary')
    return dict(memory_max_bytes=limit, anonymous_oom_kills=1,
                gpu_written_bytes=deltas['held']['pool_used_bytes'],
                held_memory_current_bytes=held,
                retained_after_free_bytes=deltas['freed']['pool_reserved_bytes'],
                retained_after_trim_bytes=deltas['trimmed']['pool_reserved_bytes'])
