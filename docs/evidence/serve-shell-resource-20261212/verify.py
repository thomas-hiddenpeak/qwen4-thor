"""Verify original TLS payloads, transaction identities, cleanup and the native contracts."""
import base64
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def get(name):
    return json.loads((HERE / name).read_bytes())


def wire(stage):
    body = json.loads(gzip.decompress((HERE / 'http.json.gz').read_bytes()))[stage]
    return {key: base64.b64decode(data, validate=True) for key, data in body.items()}


def events(raw):
    parts = raw.replace(b'\r\n', b'\n').split(b'\n\n')
    values = []
    for part in parts:
        if not part.strip() or part.startswith(b':'):
            continue
        kind, data = part.splitlines()
        value = json.loads(data.removeprefix(b'data: '))
        assert kind == ('event: ' + value['type']).encode() and value['sequence_number'] >= 0
        values.append(value)
    return values


def rows(resource):
    return {item['type']: item for item in resource['output']}


def matched(stage):
    execution, lease = get(stage + '-execution.json'), get(stage + '-lease.json')
    assert execution['status'] == 'PASSED' and execution['starts'] == 1
    assert execution['exit_code'] == 0 and execution['ports_free']
    assert execution['before'] == execution['after']
    before = execution['before']
    assert before['publication'] == 766 and before['desired'] == 'STOPPED' and len(before['hashes']) == 6
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0 and lease['lease_inherited_by_child']
    monitor = lease['nvml_session']
    assert monitor['status'] == 'OK' and monitor['worker_reaped'] and monitor['completed_queries'] > 0
    business, raw = execution['business'], wire(stage)
    assert raw.keys() == business['requests'].keys()
    for key in raw:
        assert hashlib.sha256(raw[key]).hexdigest() == business['requests'][key]['sha256']
    for contact in business['network']:
        assert contact['valid'] and contact['path'] == '/release' and contact['method'] == 'GET'
    return execution, business, raw


def read_text(items):
    return ''.join(p['text'] for p in items['message']['content'] if p['type'] == 'output_text').strip()


initial, operated, raw = matched('initial')
restart, reopened, new = matched('reopen')
assert initial['before'] == restart['before'] and initial['pid'] != restart['pid']
assert len(raw) == 18 and len(new) == 8 and reopened['reader_requests'] == 2
assert [row['credential'] for row in operated['network']] == ['direct', 'program', 'program']
assert [row['credential'] for row in reopened['network']] == ['program']
assert [json.loads(raw[n])['error']['code'] for n in ('tenant-denied', 'domain-denied')] == ['shell_network_denied'] * 2
for key in ('tenant-denied', 'domain-denied', 'foreign-response', 'foreign-container'):
    assert operated['requests'][key]['status'] == (403 if 'denied' in key else 404)
assert reopened['requests']['foreign']['status'] == 404 and reopened['requests']['no-secret-foreign']['status'] == 403
assert json.loads(new['no-secret-foreign'])['error']['code'] == 'shell_network_denied'
sequence = events(raw['direct'])
assert len(sequence) == operated['sequence'] == reopened['original_sequence']
assert [e['sequence_number'] for e in sequence] == list(range(len(sequence)))
assert events(new['original-replay']) == sequence and events(raw['direct-suffix']) == sequence[operated['cursor'] + 1:]
assert sequence[-1]['type'] == 'response.completed'
stored = json.loads(raw['direct-stored'])
assert sequence[-1]['response'] == stored and raw['direct-stored'] == new['original-stored']
assert stored['id'] == operated['direct'] == reopened['direct']
direct = rows(stored)
receipt = operated['revision']
assert direct['shell_call_output']['output'][0]['stdout'] == read_text(direct) == receipt
assert stored['tools'][0]['environment']['network_policy'] == {'type': 'allowlist', 'allowed_domains': ['127.0.0.1']}
assert raw['counter'] == b'X' and raw['saved-revision'] == receipt.encode()
program = json.loads(raw['program'])
assert program == json.loads(new['original-program']) and operated['program'] == reopened['program'] == program['id']
first, resumed = rows(program), rows(json.loads(raw['program-continuation']))
assert first['shell_call']['call_id'] == first['shell_call_output']['call_id']
assert first['program']['call_id'] == first['program_output']['call_id']
assert all(first[k] == resumed[k] for k in ('shell_call_output', 'program_output'))
assert first['shell_call_output']['output'][0]['stdout'] == first['program_output']['result'] == read_text(first) == receipt
assert raw['cancelled'] == new['original-cancelled'] and json.loads(raw['cancelled'])['status'] == 'cancelled'
assert json.loads(raw['cancelled'])['id'] == reopened['cancelled'] == operated['cancelled']
files = lambda data: {v['path'] for v in json.loads(data)['data']}
assert files(raw['files']) == files(raw['files-after-cancel']) == {'/mnt/data/count.txt', '/mnt/data/revision.txt'}
fresh = json.loads(new['fresh-program-auto'])
items = rows(fresh)
assert fresh['id'] == reopened['fresh'] and fresh['status'] == 'completed'
assert items['shell_call_output']['output'][0]['stdout'] == items['program_output']['result'] == read_text(items) == reopened['fresh_receipt']
assert reopened['fresh_receipt'] != receipt and fresh['tools'][1]['environment']['type'] == 'container_auto'
assert fresh['tools'][1]['environment']['network_policy'] == stored['tools'][0]['environment']['network_policy']
caps = json.loads(new['capabilities'])['responses']['shell']['hosted']
assert caps['allowed_callers'] == ['direct', 'programmatic'] and caps['network'] == 'allowlist'
assert caps['resource_reader'] == dict(profile='q4t-shell-resource-v1', method='GET', match='exact_uri',
                                     redirects=False, max_reads_per_action=4, max_body_bytes=65536)
expected = [e for e in sequence if e['type'].startswith('response.shell_call_output_content.')]
readers = get('readers.json')
assert set(readers) == {'python-3.55.1', 'node-7.47.0'}
assert all(r == dict(id=stored['id'], events=expected, version=k.split('-', 1)[1]) for k, r in readers.items())

cases = (HERE/'cases.txt').read_text().splitlines()
reported = (HERE/'contracts.txt').read_text().splitlines()
assert len(cases) == len(set(cases)) == 13 and reported[-1] == '13 tests, 13 passed, 0 failed, 0 skipped'
assert set(reported[:-1]) == {'[PASS] ' + name for name in cases}
minimal = (HERE/'minimal.txt').read_text().splitlines()
assert minimal[-1] == '3 tests, 3 passed, 0 failed, 0 skipped'
assert set(minimal[:-1]) == {'[PASS] ' + n for n in (HERE/'minimal-cases.txt').read_text().splitlines()}
assert (HERE/'package-tests.txt').read_text().count(' ... ok') == 4
binding = get('binding.json')
assert binding['actual']['method'] == 'GET' and binding['actual']['configured'] and not binding['actual']['request_override']
assert binding['changed_bytes_error'] == 'native hosted shell resource policy identity differs'
sources = get('source-delta.json')
manifests = json.loads(gzip.decompress((HERE/'source-manifests.json.gz').read_bytes()))
old, current = manifests['initial'], manifests['reopen']
assert old.keys() == current.keys() and len(current) == restart['protocol_sources']
assert sources['changed'] == {k: {'before': old[k], 'after': current[k]} for k in old if old[k] != current[k]}
for key, execution in (('initial', initial), ('reopen', restart)):
    assert sources[key]['protocol'] == execution['protocol'] and sources[key]['engine'] == execution['engine']
    assert sources[key]['source_count'] == execution['protocol_sources']
for path, change in sources['changed'].items():
    assert change['before'] != change['after'] and len(change['after']) == 64
    assert hashlib.sha256((ROOT/path).read_bytes()).hexdigest() == change['after']

assert get('lease-setup-failed.json')['status'] == get('quota-lease.json')['status'] == 'COMMAND_FAILED'
assert get('quota-execution.json')['status'] == 'INCOMPLETE' and get('quota-execution.json')['ports_free']
assert json.loads(wire('quota')['tenant-denied'])['error']['code'] == 'client_output_limit_exceeded'
print('Verified 13 native contracts, 4 package contracts, 28 public HTTP calls across two completed leases, and both original fixture failures.')
