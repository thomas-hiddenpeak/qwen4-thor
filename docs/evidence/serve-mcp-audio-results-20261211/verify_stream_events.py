"""Verify original MCP audio response streams and their six official SDK readers."""
import argparse
import csv
import gzip
import io
import json
import lzma
from collections import defaultdict
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
sys.path.insert(0, str(PROJECT))
from tools.serve_audit.replay_response_events import replay
from tools.serve_audit.response_event_matrix import changed_field, frames, verify_stream
from tools.serve_audit.sdk_error_evidence import checked_bytes, digest
from tools.serve_audit.speech_pressure_matrix import require

PREVIOUS = 'docs/evidence/serve-responses-interpreter-visibility-20261209/events'
READERS = ('tools/serve_audit/response_event_reader.py',
           'tools/serve_audit/response_event_reader.mjs')
CASES = {'primary/recording': 'completed', 'fallback/recording': 'completed',
         'fallback/continuation': 'completed', 'primary/malformed': 'failed'}


def captures(folder):
    source = json.loads((folder / 'streaming.json').read_bytes())
    raw = checked_bytes(folder / 'streaming.http.json.gz', source['wire_archive_sha256'])
    bodies = json.loads(gzip.decompress(raw))
    require(source['status'] == 'PASS' and source['public_requests'] == len(bodies) == 8
            and source['cases'].keys() == bodies.keys(), 'Incomplete device captures')
    streams = {k: v for k, v in source['cases'].items()
               if v['http']['media'].split(';')[0] == 'text/event-stream'}
    require(streams.keys() == CASES.keys(), 'Unexpected set of native streams')
    cases = {}
    for name, status in CASES.items():
        entry = streams[name]
        body = bodies[name].encode()
        require(entry['http']['path'] == '/v1/responses' and entry['http']['method'] == 'POST'
                and entry['http']['status'] == 200 and len(body) == entry['bytes']
                and digest(body) == entry['wire_sha256'], 'Native HTTP reply differs')
        events = frames(body)
        response_id = verify_stream(events)
        final = events[-1]['response']
        require(entry['projection'] == dict(terminal_status=status, terminal_id=response_id,
                                            events=len(events)) and final['status'] == status,
                'Device receipt and terminal event differ')
        if status == 'failed':
            require(final['error']['code'] == 'server_error'
                    and final['error']['type'] == 'mcp_audio_invalid'
                    and 'response.mcp_call.completed' in {e['type'] for e in events},
                    'Expected a response failure after the tool returned its audio')
        cases[name] = ('wire', body, events)
    return cases


def render(previous, cases, observations):
    prior = json.loads((previous / 'combined.json').read_bytes())
    data = checked_bytes(previous / 'combined.csv', prior['matrix_sha256'])
    reader = csv.DictReader(io.StringIO(data.decode()))
    rows = list(reader)
    sdks = {row['sdk'] for row in rows}
    tags = {row['event'] for row in rows}
    require(len(sdks) == 6 and len(tags) == prior['summary']['declared_types']
            and len(rows) == len(tags) * len(sdks) == len({(r['event'], r['sdk']) for r in rows})
            and set(observations) == sdks, 'Incomplete SDK event matrix')
    coverage = defaultdict(set)
    total = 0
    for sdk, actor in observations.items():
        require(actor['sdk'] == sdk and actor['cases'].keys() == cases.keys(),
                'Wrong SDK identity or corpus')
        for name, (_, _, expected) in cases.items():
            received = actor['cases'][name]
            require(received['error'] is None and len(received['events']) == len(expected),
                    f'{sdk}/{name} ended before the terminal response')
            for sent, observed in zip(expected, received['events'], strict=True):
                tag = sent['type']
                require(tag in tags and changed_field(sent, observed['value']) is None,
                        f'{sdk}/{name} altered a transmitted field of {tag}')
                if sdk.startswith('python-'):
                    require(tag in observed['declared_tags'],
                            f'{sdk}/{name} decoded {tag} as an unrelated event')
                coverage[tag, sdk].add(name)
                total += 1
    captured = {row['event'] for row in rows if any(row[k] for k in
                ('wire_cases', 'sdk_capture_cases', 'journal_cases'))}
    raw = {row['event'] for row in rows if row['wire_cases']}
    additions = {tag for tag, _ in coverage}
    require(len(captured) == prior['summary']['measured_event_types']
            and len(raw) == prior['summary']['wire_types'], 'Earlier matrix totals differ')
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=reader.fieldnames, lineterminator='\n')
    writer.writeheader()
    for row in rows:
        names = coverage.get((row['event'], row['sdk']))
        if names:
            old = set(row['wire_cases'].split())
            old.update('mcp_audio_' + name.replace('/', '_') for name in names)
            outcomes = set(row['reader_outcomes'].split()) - {'no_capture'}
            outcomes.add('declared_model' if row['sdk'].startswith('python-') else 'js_object')
            row = {**row, 'wire_cases': ' '.join(sorted(old)),
                   'reader_outcomes': ' '.join(sorted(outcomes))}
        writer.writerow(row)
    summary = dict(official_sdk_versions=sorted(sdks), original_device_streams=len(cases),
                   source_frames=sum(len(events) for _, _, events in cases.values()),
                   sdk_replay_requests=len(sdks)*len(cases), sdk_frames=total,
                   replay_model_starts=0, declared_types=len(tags), sdk_event_rows=len(rows),
                   captured_types=len(captured | additions), previous_wire_types=len(raw),
                   wire_types=len(raw | additions), new_direct_wire_types=sorted(additions - raw),
                   retained_only_types=sorted(captured - raw - additions),
                   remaining_types=sorted(tags - captured - additions),
                   previous_matrix_sha256=digest(data))
    return output.getvalue().encode(), summary


def verify(folder, previous, plan=None):
    receipt = json.loads((folder / 'stream-events.json').read_bytes())
    checked_bytes(folder / 'streaming.json', receipt['streaming_sha256'])
    checked_bytes(previous / 'combined.json', receipt['previous_receipt_sha256'])
    for name in READERS:
        checked_bytes(PROJECT / name, receipt['readers_sha256'][name])
    data = lzma.decompress(checked_bytes(folder / 'sdk-events.json.xz', receipt['observations_sha256']))
    require(digest(data) == receipt['observations_json_sha256'], 'SDK observations differ')
    observations = json.loads(data)
    cases = captures(folder)
    if plan is not None:
        repeated = replay(cases, tuple(sorted(observations)), json.loads(plan.read_bytes()))
        require(repeated == observations, 'Live SDK decoding differs from the recorded replay')
    table, summary = render(previous, cases, observations)
    require(table == checked_bytes(folder / 'stream-events.csv', receipt['matrix_sha256'])
            and summary == receipt['summary'], 'Cumulative matrix or receipt differs')
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', type=Path, default=HERE)
    parser.add_argument('--previous', type=Path, default=PROJECT / PREVIOUS)
    parser.add_argument('--sdk-plan', type=Path, help='Repeat the 24 loopback SDK requests')
    args = parser.parse_args()
    print(json.dumps(verify(args.evidence, args.previous, args.sdk_plan), sort_keys=True))
