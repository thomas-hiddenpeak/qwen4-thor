"""Check real native cancelled and completed streams against package receipts and the GPU lease."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit


def verify(directory, repo):
    sys.path.insert(0, str(repo))
    from tools.evalscope.nvml_process_query import verify_lease_samples
    from tools.serve_audit.response_event_matrix import frames

    report = json.loads((directory / 'packaged-lookup.json').read_bytes())
    client = json.loads((directory / 'standalone.json').read_bytes())['packages']['current']

    def read_capture(entry):
        compressed = (directory / entry['file']).read_bytes()
        assert hashlib.sha256(compressed).hexdigest() == entry['sha256']
        return json.loads(gzip.decompress(compressed))

    exchanges = read_capture(report['exchanges'])
    lease = read_capture(report['lease'])
    exit_state = json.loads(lease['exit.json'])
    samples = [json.loads(line) for line in lease['nvml-queries.jsonl'].splitlines()]
    verify_lease_samples(exit_state, samples)
    assert exit_state['status'] == 'COMPLETED' and exit_state['nvml_session']['worker_reaped']
    assert exit_state['poll_interval_seconds'] == 1 and exit_state['lease_inherited_by_child']
    assert samples[-1]['pids'] == [] and len(samples) == report['strict_samples']
    seen = set()
    traces = set()
    assert set(exchanges) == set(report['roles']) == {'primary', 'fallback'}
    for role, data in report['roles'].items():
        http = exchanges[role]
        assert len(http) == data['requests'] == 7 and data['model_starts'] == 1
        assert data['native_service_check'] == 'PASS' and data['cleanup']['desired'] == 'STOPPED'
        assert all(data['cleanup'][n] for n in ('normal_stop', 'owned_processes_gone', 'ports_free'))
        assert all(client['files'][n] == h for n, h in data['reader'].items())
        assert [r['method'] for r in http] == ['POST', 'GET', 'GET', 'POST', 'POST', 'GET', 'GET']
        assert all(r['status'] == 200 for r in http)
        assert all(r['trace'] and r['trace'] not in traces for r in http)
        traces.update(r['trace'] for r in http)
        assert http[0]['path'] == http[3]['path'] == '/v1/responses'
        complete = frames(http[0]['body'].encode())
        last = complete[-1]
        stored = json.loads(http[2]['body'])
        assert last['type'] == 'response.completed' and last['sequence_number'] == data['completed_sequence']
        assert last['response']['output'] == stored['output'] and last['response']['usage'] == stored['usage']
        cid = data['completed_id']
        assert last['response']['id'] == cid == stored['id']
        assert [t for t in stored['output'] if t['type'] == 'function_call'] == [data['tool_call']]
        assert data['tool_call']['name'] == 'read_publication_revision' and json.loads(data['tool_call']['arguments']) == {}
        assert data['tool_call']['call_id']
        empty = urlsplit(http[1]['path'])
        assert empty.path == http[2]['path'] == '/v1/responses/' + cid
        assert parse_qs(empty.query) == {'stream': ['true'], 'starting_after': [str(last['sequence_number'])]}
        assert http[1]['body'] == ''
        cancelled = json.loads(http[4]['body'])
        replay = frames(http[5]['body'].encode())
        confirmed = json.loads(http[6]['body'])
        assert [e['type'] for e in replay] == data['cancelled_event_types']
        assert [e['sequence_number'] for e in replay] == list(range(data['cancelled_sequence'] + 1))
        assert all(e['type'] not in ('response.completed', 'response.failed', 'response.incomplete') for e in replay)
        assert confirmed['id'] == cancelled['id'] == data['cancelled_id']
        assert confirmed['status'] == cancelled['status'] == 'cancelled'
        assert confirmed['output'] == cancelled['output'] and confirmed['usage'] == cancelled['usage']
        path = '/v1/responses/' + confirmed['id']
        assert http[4]['path'] == path + '/cancel' and urlsplit(http[5]['path']).path == http[6]['path'] == path
        assert not (seen & {cid, confirmed['id']}) and cid != confirmed['id']
        seen.update([cid, confirmed['id']])
    assert len(traces) == report['http'] == 14
    assert {p for s in samples for p in s['pids']} == {r['model_pid'] for r in report['roles'].values()}
    print(f'Verified four terminal resources using two candidate packages and {len(samples)} strict samples.')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with assertions enabled.')
    here = Path(__file__).resolve().parent
    verify(here, here.parents[2])
