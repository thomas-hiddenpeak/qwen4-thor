"""Verify the interpreter lifecycle in the original Thor streams and six stock SDKs."""
import argparse
import csv
import gzip
import io
import json
import tarfile
from pathlib import Path

from .replay_response_events import replay
from .response_event_matrix import changed_field, frames, verify_stream
from .sdk_error_evidence import checked_bytes, digest
from .speech_pressure_matrix import require
from .tool_event_evidence import DIRECTORY as PREVIOUS


DIRECTORY = 'serve-responses-interpreter-visibility-20261209'
CREATIONS = {'primary': 'default-create', 'fallback': 'included-create'}
LIFECYCLE = (
    'response.code_interpreter_call.in_progress',
    'response.code_interpreter_call_code.delta',
    'response.code_interpreter_call_code.done',
    'response.code_interpreter_call.interpreting',
    'response.code_interpreter_call.completed',
)


def check_call(events, visible, revision):
    verify_stream(events)
    items = events[-1]['response']['output']
    calls = [item for item in items if item['type'] == 'code_interpreter_call']
    require(len(calls) == 1, 'Expected one completed interpreter call')
    call = calls[0]
    steps = [event for event in events if event['type'] in LIFECYCLE]
    kinds = [event['type'] for event in steps]
    deltas = [event['delta'] for event in steps if event['type'] == LIFECYCLE[1]]
    require(deltas and kinds == [LIFECYCLE[0], *([LIFECYCLE[1]] * len(deltas)), *LIFECYCLE[2:]],
            'Incomplete or out-of-order interpreter lifecycle')
    index = items.index(call)
    require(all(event['item_id'] == call['id'] and
                event['output_index'] == index for event in steps),
            'Interpreter event associated with a different output item')
    code = ''.join(deltas)
    require(code == steps[-3]['code'] == call['code'], 'Completed code differs from its deltas')
    completed = [e['item'] for e in events if e['type'] == 'response.output_item.done'
                 and e['item']['id'] == call['id']]
    require(completed == [call], 'Interpreter item changed in the terminal response')
    expected = [{'type': 'logs', 'logs': f'{revision}\n'}] if visible else None
    require(call['status'] == 'completed' and call['outputs'] == expected,
            'Interpreter output visibility or result differs')


def captures(root):
    directory = root / 'docs/evidence' / DIRECTORY
    result = json.loads((directory / 'business.json').read_bytes())
    body = checked_bytes(directory / 'responses.tar.gz', result['captures']['sha256'])
    cases = {}
    with tarfile.open(fileobj=io.BytesIO(body)) as archive:
        for role, name in CREATIONS.items():
            wire = archive.extractfile(f'{role}/{name}.wire').read()
            observed = result['roles'][role]
            capture = observed['exchanges'][name]
            require(capture['stream'] and digest(wire) == capture['wire_sha256'],
                    'Stream differs from the native business receipt')
            events = frames(wire)
            check_call(events, name == 'included-create', result['before_revision'])
            cases[role] = ('wire', wire, events)
    return cases


def render(root, observations, *, with_mcp=False):
    base = root / 'docs/evidence' / PREVIOUS
    prior = json.loads((base / 'receipt.json').read_bytes())
    if with_mcp:
        from .verify_optional_mcp import verify

        base = root / 'docs/evidence/serve-optional-mcp-isolation-20261209'
        mcp = json.loads((base / 'business.json').read_bytes())
        require(mcp['earlier_retained_matrix_sha256'] == prior['matrix_sha256'],
                'The two qualifications use different baseline matrices')
        require(verify(root, base) == mcp['cumulative'], 'MCP business evidence differs')
        prior = mcp
    previous = checked_bytes(base / 'matrix.csv', prior['matrix_sha256'])
    grid = csv.DictReader(io.StringIO(previous.decode()))
    rows = list(grid)
    sdks = {row['sdk'] for row in rows}
    require(set(observations) == sdks and len(sdks) == 6, 'Incomplete SDK replay')
    cases = captures(root)
    coverage = {}
    frame_count = 0
    for sdk in sorted(sdks):
        actor = observations[sdk]
        require(actor['sdk'] == sdk and actor['cases'].keys() == cases.keys(),
                'SDK response set differs from the test corpus')
        for name, (_, _, expected) in cases.items():
            actual = actor['cases'][name]
            require(not actual['error'] and len(actual['events']) == len(expected),
                    'SDK stopped before the final result')
            for event, received in zip(expected, actual['events'], strict=True):
                tag = event['type']
                require(changed_field(event, received['value']) is None,
                        f'{sdk}/{name} changed fields of {tag}')
                if sdk.startswith('python-'):
                    require(tag in received['declared_tags'],
                            f'{sdk}/{name} used a fallback model for {tag}')
                coverage.setdefault((tag, sdk), set()).add(name)
                frame_count += 1
    original_tags = {row['event'] for row in rows if any(row[k] for k in
                     ('wire_cases', 'sdk_capture_cases', 'journal_cases'))}
    original_wire = {row['event'] for row in rows if row['wire_cases']}
    catalog = {row['event'] for row in rows}
    measured = {tag for tag, _ in coverage}
    require(measured <= original_tags and measured - original_wire == set(LIFECYCLE),
            'Retained coverage or interpreter event catalog changed')
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=grid.fieldnames, lineterminator='\n')
    writer.writeheader()
    for row in rows:
        roles = coverage.get((row['event'], row['sdk']), ())
        if roles:
            names = set(row['wire_cases'].split())
            names.update('interpreter_' + CREATIONS[role].replace('-', '_') for role in roles)
            outcomes = set(row['reader_outcomes'].split()) - {'no_capture'}
            outcomes.add('declared_model' if row['sdk'].startswith('python-') else 'js_object')
            row = {**row, 'wire_cases': ' '.join(sorted(names)),
                   'reader_outcomes': ' '.join(sorted(outcomes))}
        writer.writerow(row)
    summary = dict(sdk_requests=len(sdks)*len(cases), sdk_frames=frame_count, model_starts=0,
                   source_frames=sum(len(events) for _, _, events in cases.values()),
                   previous_measured_types=len(original_tags), measured_event_types=len(original_tags | measured),
                   declared_types=len(catalog), previous_wire_types=len(original_wire),
                   wire_types=len(original_wire | measured), new_direct_wire_types=sorted(measured-original_wire),
                   remaining_types=sorted(catalog-original_tags-measured), previous_matrix_sha256=digest(previous))
    return output.getvalue().encode(), summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--sdk-plan', type=Path, help='Repeat both loopback requests with each pinned SDK')
    parser.add_argument('--with-mcp', action='store_true',
                        help='Include both qualified streams of a failed optional MCP listing')
    args = parser.parse_args()
    folder = args.root / 'docs/evidence' / DIRECTORY / 'events'
    receipt_name = 'combined.json' if args.with_mcp else 'receipt.json'
    matrix_name = 'combined.csv' if args.with_mcp else 'matrix.csv'
    receipt = json.loads((folder/receipt_name).read_bytes())
    packed = checked_bytes(folder/'observations.json.gz', receipt['observations_sha256'])
    observations = json.loads(gzip.decompress(packed))
    if args.sdk_plan:
        actual = replay(captures(args.root), tuple(observations), json.loads(args.sdk_plan.read_bytes()))
        require(actual == observations, 'Repeated SDK decoding differs from the recorded observations')
    matrix, summary = render(args.root, observations, with_mcp=args.with_mcp)
    require(checked_bytes(folder/matrix_name, receipt['matrix_sha256']) == matrix and
            receipt['summary'] == summary, 'Interpreter SDK matrix differs from its sources')
    print(json.dumps(summary))


if __name__ == '__main__':
    main()
