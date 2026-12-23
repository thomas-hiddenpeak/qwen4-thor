"""Compare terminal readers to retained native SSE through six installed official SDKs."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess

from .replay_response_events import replay_endpoint
from .response_event_matrix import DIRECTORY, changed_field, frames, load_corpus, verify_stream
from .sdk_error_evidence import checked_bytes, digest
from .speech_pressure_matrix import require

ROOT = Path(__file__).resolve().parents[2]


def sources():
    evidence = ROOT / 'docs/evidence'
    receipt = json.loads((evidence / DIRECTORY / 'receipt.json').read_bytes())
    spec = json.loads(checked_bytes(evidence / DIRECTORY / 'sources.json', receipt['sources_sha256']))
    _, old = load_corpus(ROOT, spec)
    cases = {name: old[name] for name in ('function_reasoning', 'incomplete', 'stream_error')}
    public = json.loads((evidence / 'serve-responses-errors-20261126/cpu-captures.json').read_bytes())
    expected = json.loads((evidence / 'serve-historical-event-types-20261209/http.json').read_bytes())
    raw = public['sse'].encode()
    require(digest(raw) == expected['captures']['public_failure']['wire_sha256'], 'public failure changed')
    cases['public_failure'] = ('wire', raw, frames(raw))
    return cases, spec['sdk_versions']


def verify(name, events, result):
    identifier = verify_stream(events)
    last = events[-1]
    if name == 'stream_error':
        require(result['kind'] in ('event_error', 'sdk_error'), 'missing stream error')
        for field in ('code', 'message', 'param'):
            require(result[field] == last[field], f'stream error {field} differs')
        if result['kind'] == 'event_error':
            require(result['response_id'] == identifier and
                    result['sequence_number'] == last['sequence_number'], 'stream error lost context')
        return result
    resource = last['response']
    require(result['kind'] == 'resource', f'{name} did not return its resource')
    difference = changed_field(resource, result['resource'])
    require(difference is None, f'{name} resource changed at {difference}')
    return dict(kind='resource', id=identifier, status=resource['status'],
                error=resource.get('error'), incomplete_details=resource.get('incomplete_details'))


def run(plan, client_root=ROOT, *, recovery=False):
    cases, versions = sources()
    interruption = None
    if recovery:
        _, raw, events = cases['function_reasoning']
        after = 7
        separator = b'\r\n\r\n' if b'\r\n\r\n' in raw else b'\n\n'
        chunks = raw.split(separator)
        prefix = separator.join(chunks[:after + 1]) + separator
        require(frames(prefix) == events[:after + 1], 'cut must follow a complete event')
        suffix = raw[len(prefix):]
        require(frames(suffix) == events[after + 1:], 'resume suffix changed')
        interruption = dict(id=verify_stream(events), after=after, prefix=prefix, suffix=suffix)
        cases = dict(interrupted=cases['function_reasoning'], stream_error=cases['stream_error'])
    require(set(versions) == set(plan['sdks']), 'SDK plan differs from the recorded versions')
    clients = (client_root / 'tools/serve_responses').resolve(strict=True)
    readers = {name: digest((clients / name).read_bytes()) for name in
               ('stream_client.py', 'stream_client.mjs', 'stream_client.d.mts')}
    observations = {}
    with replay_endpoint(cases, interruption=interruption) as (base, counts):
        for version in versions:
            python = version.startswith('python-')
            location = plan['sdks'][version]
            cmd = ([location, '-B', '-m', 'tools.serve_audit.response_terminal_sdk'] if python else
                   [plan['node'], ROOT / 'tools/serve_audit/response_terminal_sdk.mjs'])
            filename = 'stream_client.py' if python else 'stream_client.mjs'
            request = dict(base=base, cases=list(cases), package=location, reader=str(clients/filename))
            if recovery:
                request['recovery'] = True
            before = counts.copy()
            raw = subprocess.check_output(cmd, input=json.dumps(request), text=True, cwd=ROOT, timeout=100)
            received = json.loads(raw)
            modes = ({'sync_create', 'sync_stream', 'async_create', 'async_stream'} if python
                     else {'create', 'stream'})
            require(received['sdk'] == version and set(received['modes']) == modes, 'unexpected SDK modes')
            require(received['reader_sha256'] == readers[filename], 'SDK used a different reader')
            expected = Counter({case: len(modes) for case in cases})
            if recovery:
                expected['retrieve'] = len(modes)
            require(counts - before == expected, f'{version} expected {expected}, received {counts - before}')
            observations[version] = {}
            for mode, results in received['modes'].items():
                require(set(results) == set(cases), 'case missing from SDK')
                if recovery:
                    resumed = results['interrupted']
                    final = cases['interrupted'][2][-1]
                    require(resumed['kind'] == 'resumed' and resumed['checkpoint'] ==
                            dict(response_id=interruption['id'], sequence_number=interruption['after']),
                            'wrong position after a broken connection')
                    require(resumed['final'] == dict(response_id=interruption['id'],
                                                    sequence_number=final['sequence_number']),
                            'wrong final resume position')
                    require(changed_field(final['response'], resumed.pop('resource')) is None,
                            'resumed resource differs from the intact wire')
                    fault = results['stream_error']
                    events = cases['stream_error'][2]
                    verify('stream_error', events, fault)
                    require(fault['checkpoint'] == dict(response_id=verify_stream(events),
                                                        sequence_number=events[-2]['sequence_number']),
                            'SDK error lost its preceding checkpoint')
                    observations[version][mode] = results
                else:
                    observations[version][mode] = {k: verify(k, cases[k][2], v) for k, v in results.items()}
    return dict(requests=sum(counts.values()), requests_by_case=dict(counts), readers=readers, model_starts=0,
                captures={k: dict(frames=len(c[2]), sha256=digest(c[1])) for k, c in cases.items()},
                sdks=observations)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk-plan', type=Path, required=True)
    parser.add_argument('--client-root', type=Path, default=ROOT,
                        help='Source checkout or the clients directory of a verified engine package.')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--recovery', action='store_true',
                        help='Break a real socket and resume its retained events with GET.')
    args = parser.parse_args()
    record = run(json.loads(args.sdk_plan.read_bytes()), args.client_root, recovery=args.recovery)
    with args.output.open('x') as stream:
        json.dump(record, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
