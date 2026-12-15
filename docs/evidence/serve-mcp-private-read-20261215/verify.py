"""Check the full sequence of the private MCP trials offline. No account needed."""
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples

STAGE = HERE.parent/'serve-reader-provider-release-20261215'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify():
    receipt = json.loads((HERE/'exit.json').read_bytes())
    samples = [json.loads(line) for line in (HERE/'nvml-queries.jsonl').read_bytes().splitlines()]
    verify_lease_samples(receipt, samples)
    assert all(not row['pids'] for row in samples)
    assert receipt['command'][5] == str((HERE/'loopback.py').relative_to(ROOT))
    events = [json.loads(x) for x in (HERE/'events.jsonl').read_bytes().splitlines()]
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == 'COMPLETED'
    assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 150
    assert all(not e.get('conflicts') and not e.get('unreadable_processes') for e in events)
    observed = json.loads((HERE/'observed.json').read_bytes())
    module = ROOT/'tools/serve_responses/private_mcp_probe.py'
    role = json.loads((STAGE/'registration/packages.json').read_bytes())['primary']
    release = json.loads((STAGE/'issued.json').read_bytes())['publication']
    assert release['publication_revision'] == 786
    assert release['primary'] == role['manifest_sha256'] == observed['manifest']
    assert observed['engine'] == role['binary'] == release['engine']
    assert observed['program'] == sha(module)
    assert observed['records'] == dict(a=sha(STAGE/'issued.json'), b=sha(STAGE/'registration/conditions.json'))
    assert observed['private_directory_removed'] is True
    assert observed['model_starts'] == observed['live_accounts'] == observed['external_requests'] == 0
    units = (HERE/'units.log').read_text()
    tests = re.findall(r'    def (test_\w+)\(', module.with_name('test_' + module.name).read_text())
    assert len(tests) == 11 and 'Ran 11 tests' in units and units.rstrip().endswith('OK')
    assert all('.PrivateMcp.' + name + ') ... ok' in units for name in tests)

    def outcome(status, events, rc=1):
        return dict(events=events, status=status, rc=rc)

    before, after = ['-:401', '-:403'], ['-:401', '-:401']
    catalog = ['init', 'ready', 'page1', 'page2']
    read = ['init', 'ready', 'read']
    a, b = [[k + ':' + action for action in catalog + read] for k in 'ab']
    only = before + a
    paired = only + b + a
    expected = {
        'offline': outcome('mcp_binding_checked', [], 0),
        'unapproved': outcome('preflight_failed', []),
        'single': outcome('mcp_record_matched', only + after, 0),
        'paired': outcome('mcp_tenant_records_matched', paired + after, 0),
        'outage': outcome('anonymous_denial_unconfirmed', ['-:502']),
        'public': outcome('anonymous_denial_unconfirmed', ['-:' + v for v in catalog]),
        'schema': outcome('catalog_mismatch', before + a[:4]),
        'loop': outcome('catalog_unavailable', before + a[:4]),
        'wrong_uri': outcome('resource_binding_mismatch', only),
        'extra': outcome('resource_binding_mismatch', only),
        'changed': outcome('record_mismatch', only),
        'echo': outcome('invalid_record', only),
        'cross_a': outcome('tenant_record_crossover', paired),
        'cross_b': outcome('tenant_record_crossover', only + b),
        'rpc': outcome('authorized_read_failed', only),
        'lost': outcome('preflight_failed', only),
        'after': outcome('final_anonymous_denial_unconfirmed', paired + ['-:502']),
    }
    assert observed['cases'] == expected
    lines = [f"{case} {e['status']} {len(e['events'])}" for case, e in expected.items()]
    assert (HERE/'loopback.log').read_text().splitlines() == lines
    stream = [event for item in observed['cases'].values() for event in item['events']]
    assert len(stream) == 170 and sum(v.endswith(':read') for v in stream) == 18
    assert sum(v.endswith(':page2') for v in stream) == 21
    print('Verified 11 offline tests and 17 MCP cases, 170 local TLS requests, no tool execution.')


if __name__ == '__main__':
    verify()
