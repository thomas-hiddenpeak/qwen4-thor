"""Replay the private TLS admission comparison without running a listener."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

d = Path(__file__).resolve().parent
root = d.parents[2]
sys.path.insert(0, str(root))
from tools.ci.native_relink import check
from tools.serve_reliability.ingress_pressure import verify


def read(path):
    return json.loads((d / path).read_bytes())


def records(path):
    return [json.loads(line) for line in gzip.decompress((d / path).read_bytes()).splitlines()]


parent = d.parent / 'serve-http-pressure-20261214'
previous = read(parent / 'native.json')
next_build = read('ingress.json')
assert check(previous, next_build, read(parent / 'intermediates.json')) == []
assert next_build['prior_ingress'] == previous['ingress'] != next_build['ingress']
assert previous['candidate_protocol'] == next_build['candidate_protocol']
assert previous['candidate_engine'] == next_build['candidate_engine']
assert previous['lib'] == next_build['lib'] and next_build['changed'] == {}
src = 'src/service/ingress_main.cpp'
obj = 'CMakeFiles/q4t_ingress.dir/' + src + '.o'
assert next_build['recompiled'] == [obj] and obj not in next_build['retained']
pins = read('intermediates.json')
assert pins[obj] != previous['retained'][obj] and pins['q4t-ingress'] == next_build['ingress']
assert pins['q4t'] == previous['candidate_engine']
assert read('verified.json') == dict(rebuild_direct=[], reuse_direct={}, files_verified=True)
assert 'reused 18 gateway link inputs' in (d/'build.log').read_text()
old, current = read('semantics.json')[src]
assert current != old and current == hashlib.sha256((root / src).read_bytes()).hexdigest()
assert next_build['gateway_source'] == {src: current}
assert read(root/'docs/serve-input-semantics-v1.json')['sources_sha256'][src] == current
assert read(root/'tools/serve_audit/inventory.json')['sources_sha256'][src] == current
assert read('inventory.json')['inventory_current'] and not read('inventory.json')['errors']
assert read('first-exit.json')['status'] == 'COMMAND_FAILED'
first = read('first-candidate.json')
assert first['queued'][0] == 503 and first['queued'][1]['error']['code'] == 'service_binding_unavailable'
assert first['ingress'] == next_build['ingress'] and first['survived_zero']
assert b'operations.server_port' in gzip.decompress((d/'fixture.patch.gz').read_bytes())
lease = read('lease.json')
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
assert lease['nvml_session']['status'] == 'OK' and lease['nvml_session']['worker_reaped']
events = records('events.jsonl.gz')
assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 55
samples = records('nvml-queries.jsonl.gz')
assert len(samples) == lease['nvml_session']['completed_queries'] > 0
assert all(row['status']=='OK' and not row['pids'] for row in samples)
base, candidate = read('before.json'), read('candidate.json')
assert base['ingress'] == previous['ingress'] and candidate['ingress'] == next_build['ingress']
assert not base['survived_zero'] and base['listener_yields'] == 0
assert base['stream_tail'] == candidate['stream_tail'] and base['port_released']
assert candidate['backend'][:1] == base['backend'] and candidate['pid'] != base['pid']
verify(candidate)
print('PASS native TLS gateway, established SSE, queued request, auth rejection, stop under pressure')
