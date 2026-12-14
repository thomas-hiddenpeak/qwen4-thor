"""Replay the two observation windows and both business runs without hardware."""
import gzip
from hashlib import sha256
import json
import math
from pathlib import Path
import struct

D = Path(__file__).resolve().parent
ROOT = D.parents[2]
BASE = D.parent / 'serve-worker-visibility-20261214'
FREEZE = D.parent / 'serve-recovery-distribution-20261214'
ISSUED = D.parent / 'serve-inference-contract-release-20261214'
MIB = 1 << 20


def read(name):
    return json.loads((D / name).read_bytes())


def unpack(name):
    return gzip.decompress((D / (str(name) + '.gz')).read_bytes())


def identity(files):
    rows = ''.join(f'{k}:{v}\n' for k, v in sorted(files.items()))
    return sha256(rows.encode()).hexdigest()


native = read('native.json')
previous = read(BASE / 'native.json')
sources = unpack('sources.json')
assert sha256(sources).hexdigest() == native['candidate_sources_sha256']
sources = json.loads(sources)
assert len(sources) == native['native_inputs'] == 1152
assert identity(sources) == native['candidate_protocol']
old = json.loads(unpack(BASE / 'sources.json'))
assert identity(old) == previous['candidate_protocol'] == native['prior_protocol']
assert previous['candidate_engine'] == native['prior']
assert previous['lib'] == native['previous_archive']
header = 'include/q4t/server/auxiliary_resources.h'
assert native['changed'] == {header: [old[header], sources[header]]}
assert old[header] != sources[header] == sha256((ROOT / header).read_bytes()).hexdigest()
assert old | {header: sources[header]} == sources
log = unpack('build.log').decode()
assert 'warning:' not in log and 'error:' not in log
assert log.splitlines()[-1] == 'built ' + native['candidate_engine']
objects = [line.split()[1] for line in log.splitlines() if line.startswith('compiled ')]
assert sorted(objects) == native['recompiled'] and len(set(objects)) == 129
assert set(objects) <= read('intermediates.json').keys()
preview = read('preview.json')
primary, fallback = (json.loads(unpack(FREEZE / (r + '-inputs.json'))) for r in ('primary', 'fallback'))
assert {k: v for k, v in sources.items() if primary[k] != v} == preview['changes']
kept = {k: v for k, v in fallback.items() if primary[k] != v}
assert len(kept) == 3 and kept == preview['retained_fallback_inputs']
assert not kept.keys() & preview['changes'].keys() and len(preview['changes']) == 59
candidate = preview['bindings']['candidate']
assert identity(sources) == candidate['primary']['protocol_sha256']
assert identity(sources | kept) == candidate['fallback']['protocol_sha256']
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert [r['status'] for r in preview['transitions']] == ['needs_review'] * 6
tests = (D / 'repro.txt').read_text().splitlines()
before = (D / 'before.log').read_text().splitlines()
unit = (D / 'unit.log').read_text().splitlines()
assert len(set(tests)) == 3
assert before[-1] == '3 tests, 0 passed, 3 failed, 0 skipped'
assert unit[-1] == '41 tests, 41 passed, 0 failed, 0 skipped'
assert len({s for s in unit if s.startswith('[PASS] ')}) == 41
assert all('[FAIL] ' + name in before and '[PASS] ' + name in unit for name in tests)
kernel = read('kernel.json')
assert kernel['removed'] and not any(kernel['events'].values())
assert kernel['limit'] == 768 * MIB and len(kernel['samples']) == 6
assert len({r['pid'] for r in kernel['samples']}) == 6 and all(r['uid'] > 0 for r in kernel['samples'])
for i, mode in enumerate(('resident', 'metadata', 'transient')):
    for j, version in enumerate(('before', 'after')):
        r = kernel['samples'][i * 2 + j]
        assert (r['mode'], r['version']) == (mode, version)
        assert r['pending'] == (225 * MIB if mode == 'metadata' else 0)
        assert r['peak'] - r['initial'] >= 60 * MIB
        assert r['required'] == 737 * MIB and r['required'] + r['initial'] < kernel['limit']
        assert (r['required'] + r['current'] < kernel['limit']) == r['fresh'] == (mode == 'transient')
        assert r['calls'] == 1 + j and r['recovered'] == 1
        assert r['admitted'] == (version == 'before' or r['fresh'])

issued = read(ISSUED / 'issued.json')['publication']
data = unpack(D.parent / 'serve-auxiliary-reservations-20261214/reference.bf16')
assert sha256(data).hexdigest() == '674fb389dd9a50243e8ba1b216ff7eb66c2a82f077e311bb50702a1e0376982e'
reference = [struct.unpack('<f', struct.pack('<I', t << 16))[0] for t in struct.unpack('<1024H', data)]
norm = math.sqrt(math.fsum(v * v for v in reference))
reference = [v / norm for v in reference]
assert "ready['load_attempts']==1" in (D / 'first-error.log').read_text()
for prefix, expected in [('first-', 'COMMAND_FAILED'), ('', 'COMPLETED')]:
    result = read(prefix + 'result.json')
    lease = read(prefix + 'lease.json')
    nvml = lease['nvml_session']
    assert lease['status'] == expected and lease['child_returncode'] == int(bool(prefix))
    assert lease['compute_backend'] == 'nvml' and nvml['worker_reaped'] and nvml['status'] == 'OK'
    events = [json.loads(s) for s in unpack(prefix + 'events.jsonl').splitlines()]
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == expected and not any(
        r.get('conflicts') or r.get('unreadable_processes') for r in events)
    elapsed = events[-1]['monotonic'] - events[0]['monotonic']
    assert 0 < elapsed < 420
    queries = [json.loads(s) for s in unpack(prefix + 'nvml-queries.jsonl').splitlines()]
    assert len(queries) == nvml['queries'] == nvml['completed_queries']
    assert all(q['status'] == 'OK' and q['worker_pid'] == nvml['worker_pid'] for q in queries)
    assert {tuple(q['pids']) for q in queries} == {(), (result['pid'],)}
    assert result['starts'] == 1 and result['engine'] == native['candidate_engine']
    assert result['protocol'] == native['candidate_protocol'] and result['ingress'] == native['ingress']
    assert result['registered_revision'] == 782 and result['registered_engine'] == issued['engine']
    assert result['manifest'] == issued['primary'] and len(result['protected']) == 13
    assert result['model_exit'] == 0 and result['protected_unchanged'] and result['ports_free']
    assert read(prefix + 'cleanup.json') == dict(removed=True, child=int(bool(prefix)),
                                                domain=read(prefix + 'domain.json')['domain_id'])
    business = read(prefix + 'business.json')
    assert business['restored'] and not any(business['events'].values())
    rows = {v['label']: v for v in business['observations']}
    assert all(r['ready'] == 200 and r['pid'] == result['pid'] and r['events'] == business['events']
               for r in rows.values())
    health = business['embedding_health']
    assert health['initial']['load_attempts'] == 0 and health['initial']['state'] == 'configured'
    for n in range(3):
        label = 'socket' + str(n)
        assert rows[label + '-held']['reserved'] == 225 * MIB and not rows[label + '-released']['reserved']
        assert health[label]['state'] == 'loading' and health[label]['load_attempts'] == (1 if prefix else 2)
        assert business['pongs'][n] == label and business['upgrades'][n]['upgrade_verified']
    assert all(not r['load_failures'] and not r['core_readiness_dependency'] for r in health.values())
    assert health['resident']['state'] == 'ready' and health['resident']['load_attempts'] == 2
    assert health['resident']['device_bytes'] > 0 and business['embedding'] == 200
    response = read(prefix + 'answer.wire')
    assert response['model'] == read(prefix + 'embedding.json')['model'] == 'qwen3-embedding-0.6b'
    assert read(prefix + 'embedding.json')['input'] == '!'
    assert response['usage']['total_tokens'] == response['usage']['prompt_tokens'] > 0
    assert len(response['data']) == 1 and response['data'][0]['index'] == 0
    x = response['data'][0]['embedding']
    assert len(x) == 1024 and all(map(math.isfinite, x))
    norm2 = math.fsum(v * v for v in x)
    cosine = math.fsum(a * b for a, b in zip(x, reference))
    maximum = max(abs(a - b) for a, b in zip(x, reference))
    assert business['quality'] == dict(cosine=cosine, maximum=maximum, norm2=norm2,
                                       dimensions=len(x), reference_sha256=sha256(data).hexdigest())
    assert abs(norm2 - 1) < 2e-6 and cosine >= .999 and maximum <= .005
    print(f'{expected}, {elapsed:.2f}s, {len(queries)} samples, cosine {cosine:.8f}')
    if prefix:
        assert result['status'] == 'INCOMPLETE' and 'chat' not in business
        continue
    assert result['status'] == business['status'] == 'PASS' and business == result['business']
    assert [s['status'] for s in business['upgrades']] == [101, 101, 101, 503, 101]
    assert all(r['tenant'] == 'alpha' for r in business['upgrades'])
    assert health['resident'] == health['final']
    assert read('refused.wire')['error']['code'] == business['upgrades'][3]['error'] == 'memory_pressure'
    assert all(rows[k]['headroom'] < 737 * MIB and not rows[k]['reserved'] for k in ('limited', 'rejected'))
    assert rows['held']['reserved'] == 225 * MIB and not rows['drained']['reserved']
    assert rows['ready']['limit'] == rows['drained']['limit'] == 24576 * MIB
    assert business['pongs'][-2:] == ['before-chat', 'after-chat']
    answer = read('chat.wire')['choices'][0]
    assert answer['message']['content'].strip() == business['chat']['answer'] == '42'
    assert answer['finish_reason'] == 'stop' and business['chat']['status'] == 200
print('41 contracts, six kernel controls, one corrected business pass. Physical aggregate remains open.')
