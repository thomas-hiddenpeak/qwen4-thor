"""Check the native build, historical reader, leases and original HTTP exchanges."""
from base64 import b64decode
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
import business
from pairs import cases, digest, inputs, OLD, read, STRICT
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.project_tasks import engine, migration, store


def native():
    build, plan = read(HERE/'native-build.json'), read(HERE/'planner.json')
    previous, current = read(OLD/'protocol.json.gz'), read(HERE/'protocol.json.gz')
    assert set(previous) == set(current) and len(current) == build['native_inputs'] == 1152
    assert build['changed'] == {k:[previous[k],v] for k,v in current.items() if v != previous[k]}
    assert set(build['changed']) == {'src/server/chat_capabilities.cpp', 'src/server/legacy_tools.cpp'}
    assert all(digest(ROOT/k) == v for k,v in current.items())
    assert plan['driver'] == digest(OLD/'canonical.cpp')
    assert plan['production'] == build['candidate']
    assert build['prior'] == read(OLD/'planner.json')['production']
    assert build['previous_archive'] == read(OLD/'native-build.json')['lib']
    assert plan['libraries'] == {**read(OLD/'planner.json')['libraries'], 'libq4t_server.a':build['lib']}
    assert sha256(gzip.decompress((HERE/'protocol.json.gz').read_bytes())).hexdigest() == plan['sources']
    identity = ''.join(f'{k}:{current[k]}\n' for k in sorted(current))
    assert sha256(identity.encode()).hexdigest() == plan['protocol'] == build['protocol']
    assert set(build['recompiled']) == {'legacy_tools.cpp'} | {
        p.name for p in (ROOT/'src/server').glob('*.cpp')
        if '#include "q4t/server/chat_protocol_identity.h"' in p.read_text()}
    log = (HERE/'build.log').read_text()
    assert build['candidate'] in log and 'warning:' not in log
    tests = (HERE/'final-tests.log').read_text()
    suite = (ROOT/'tests/server_legacy_tools_test.cpp').read_text()
    assert set(re.findall(r'^\[PASS\] (legacy_\w+)$', tests, re.M)) == set(re.findall(r'Q4T_TEST\((legacy_\w+)\)', suite))
    assert '17 tests, 17 passed, 0 failed, 0 skipped' in tests
    assert read(HERE/'inventory.log')['inventory_current']
    assert (HERE/'client.log').read_text().strip().endswith('OK')
    assert 'pass 93' in gzip.decompress((HERE/'node.log.gz').read_bytes()).decode()
    assert 'pass 1' in (HERE/'node6.log').read_text()
    print('PASS native build, original 17 C++ tests, client contracts and inventory')
    return build


def probes():
    from tools.serve_protocol.build_probe import SOURCES
    proof = read(HERE/'probe.json.gz')
    assert proof['build']['sources'] == {p:digest(ROOT/p) for p in SOURCES}
    assert proof['build']['protocol_header_sha256'] == proof['production_header']
    assert proof['result']['passed'] and proof['explicit'].strip().endswith('OK')
    selected = {r['id']:r['fixture'] for r in cases()}
    assert [json.loads(line) for line in proof['inputs'].splitlines()] == [
        selected[name] for name in (HERE/'legacy.txt').read_text().splitlines()]
    assert proof['production'] == proof['standalone']
    assert [json.loads(line) for line in proof['production'].splitlines()] == [
        r['native'] for r in read(HERE/'contracts.json')]
    print('PASS standalone and production probe outputs match byte for byte')


def contracts():
    selected = {r['id']:r for r in cases() if r['id'].startswith('legacy-') or r['field']=='parallel_tool_calls'}
    results = read(HERE/'contracts.json')
    assert list(selected) == (HERE/'legacy.txt').read_text().splitlines() == [r['id'] for r in results]
    assert len(results) == 59 and sum(r['expected'] for r in results) == 30
    for row in results:
        case = selected[row['id']]
        assert row['passed'] and row['native']['accepted'] == row['expected'] == case['expected']
        assert not case['expected'] or row['shape_accepted']
        assert case['shape_expected'] in (None, row['shape_accepted'])
    pairs = read(HERE/'pairs.json.gz')
    sorted_control = read(HERE/'sorted.json.gz')
    assert pairs.keys() == sorted_control.keys() == inputs().keys() and len(pairs) == 13
    differences = 0
    for name, pair in pairs.items():
        assert pair['before']['error']['param'] == 'parallel_tool_calls'
        assert pair['current'] == pair['modern'] and pair['current']['parallel'] and not pair['current']['legacy']
        assert pair['serial'] == pair['omitted'] == pair['previous_default']
        assert pair['serial']['legacy'] and not pair['serial']['parallel']
        checks = pair['schemas']
        assert all(checks[k] for k in ('chat','vision','preflight','bundle'))
        assert not checks['primary'] and not checks['fallback']
        control = sorted_control[name]
        a,b = control['current'],control['modern']
        assert {k for k in a if a[k] != b[k]} <= {'prompt'}
        differences += a != b
    assert differences == 11 and pairs['legacy/concurrent']['schemas']['official']
    print('PASS 59 schema/native comparisons and 13 ordered pairs, sorted-member control preserved')


def replay():
    data = read(HERE/'http.json.gz')
    rows = data['exchanges']
    assert tuple(r['name'] for r in rows) == business.LIVE and len(rows) == 4
    pending = iter(rows)

    def exchange(label, path, body):
        r = next(pending)
        assert (r['name'], r['path'], r['status']) == (label, path, 200)
        req, raw = (b64decode(r[k], validate=True) for k in ('request', 'response'))
        assert req == business.encode(body) and sha256(req).hexdigest() == r['request_sha256']
        assert sha256(raw).hexdigest() == r['wire_sha256']
        return business.read_reply(body, raw, r['media'])

    result = business.workflow(exchange, 'qwen3.8-flash-next', ROOT)
    assert next(pending, None) is None and result['correct'] and result['project_reads'] == 2
    assert result['batch']['json'] == result['batch']['stream'] == list(business.PATHS)
    for version in ('6.34.0', '7.47.0'):
        sdk = read(HERE/f'sdk-{version[0]}.json')
        assert sdk['version'] == version
        assert sdk['summary'] == dict(result['batch'], named=[business.PATHS[0]], answer=result['citations'])
    return result, data['samples']


def device(build):
    result, samples = replay()
    station = read(HERE/'device.json')
    registered = read(HERE.parent/'serve-inference-contract-release-20261214/issued.json')['publication']
    assert station['status'] == 'PASS' and station['starts'] == 1 and station['model_exit'] == 0
    assert station['engine'] == build['candidate'] != registered['engine']
    assert station['registered_revision'] == registered['publication_revision'] == 782
    assert station['manifest'] == registered['primary'] and station['registered_engine'] == registered['engine']
    assert station['protected'] == read(STRICT/'device.json')['protected'] and len(station['protected']) == 13
    assert station['protocol'] == build['protocol'] and station['ports_free'] and station['protected_unchanged']
    assert 0 < station['lease_seconds'] < 600
    lease = read(HERE/'lease.json')
    verify_lease_samples(lease, samples)
    assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml' and lease['status']=='COMPLETED'
    assert not samples[0]['pids'] and not samples[-1]['pids']
    assert {pid for s in samples for pid in s['pids']} == {station['pid']}
    caps = station['business']['capabilities']
    assert caps['parallel'] and caps['parallel_default'] is False
    assert caps['parallel_response'] == 'tool_calls' and caps['parallel_result_role'] == 'tool'
    assert station['business'] == dict(result, requests=4, capabilities=caps)
    print('PASS one private lease, four Chat exchanges, two document reads and both pinned Node versions')


def tasks():
    prior, = [r for r in read(ROOT/migration.REGISTRY)['releases'] if r.get('source_commit') == '5c9b5fd66ea08b01054f7493dbbb358403436925']
    upgrade = read(HERE/'upgrade.json')
    assert prior['archive_sha256'] == upgrade['archive_sha256'] == digest(HERE/'source-history.tar.gz')
    assert prior['evidence'] == str((HERE/'source-history.tar.gz').relative_to(ROOT))
    assert upgrade['commit'] == '5c9b5fd66ea08b01054f7493dbbb358403436925'
    assert store.digest(prior['runtime_sources']) == upgrade['source_digest']
    assert upgrade['source_digest'] == read(OLD/'upgrade.json')['reader_digest']
    now = engine.sources()
    assert store.digest(now) == upgrade['reader_digest']
    assert sorted(k for k in now if prior['runtime_sources'][k]!=now[k]) == upgrade['affected'] == [
        'tools/examples/chat_client.py', migration.REGISTRY]
    check = upgrade['checked']
    assert check['verified_snapshot'] and check['altered_source'] == 'runtime_unsupported'
    assert check['repeated_tool_reads'] == 0 and check['explicit_known_result_model_calls'] == 1
    assert {v['before'] for v in check['tasks'].values()} == {
        'COMPLETED', 'TOOLS_PENDING', 'REQUEST_UNKNOWN', 'TOOL_UNKNOWN'}
    assert all(v['before'] == v['after'] for v in check['tasks'].values())
    print('PASS four explicit historical source upgrades on Thor')


if __name__ == '__main__':
    contracts()
    probes()
    tasks()
    device(native())
