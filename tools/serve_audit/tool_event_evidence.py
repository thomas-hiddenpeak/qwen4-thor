"""Join retained shell-command and MCP-failure responses to the public SDK event matrix."""
import argparse
import csv
import gzip
import io
import json
from pathlib import Path

from . import response_event_matrix as baseline
from .replay_response_events import replay
from .sdk_error_evidence import checked_bytes, digest
from .speech_pressure_matrix import require

DIRECTORY = 'serve-response-tool-event-readers-20261209'


def retained_tools(cases):
    shell = cases['local_command'][2]
    added, = [e for e in shell if e['type'] == 'response.shell_call_command.added']
    done, = [e for e in shell if e['type'] == 'response.shell_call_command.done']
    pieces = [e for e in shell if e['type'] == 'response.shell_call_command.delta']
    owner = (added['output_index'], added['command_index'])
    item = shell[-1]['response']['output'][owner[0]]
    require(pieces and all((e['output_index'], e['command_index']) == owner for e in [*pieces, done])
            and added['command'] + ''.join(e['delta'] for e in pieces) == done['command']
            and item['type'] == 'shell_call' and item['action']['commands'][owner[1]] == done['command'],
            'Shell command fragments differ from the completed call')
    mcp = cases['mcp_failure'][2]
    failed, = [e for e in mcp if e['type'] == 'response.mcp_call.failed']
    item = mcp[-1]['response']['output'][failed['output_index']]
    require(item['id'] == failed['item_id'] and item['type'] == 'mcp_call' and
            item['status'] == 'failed' and item['error'], 'Missing retained MCP error')


def joined(root, additions):
    base = root / 'docs/evidence' / baseline.DIRECTORY
    receipt = json.loads((base / 'receipt.json').read_bytes())
    original = json.loads(checked_bytes(base / 'sources.json', receipt['sources_sha256']))
    tags, previous = baseline.load_corpus(root, original)
    packed = checked_bytes(base / 'sdk-observations.json.gz', receipt['observations_sha256'])
    previous_sdks = json.loads(gzip.decompress(packed))
    folder = root / 'docs/evidence' / DIRECTORY
    spec = json.loads((folder / 'sources.json').read_bytes())
    catalog, cases = baseline.load_corpus(root, spec)
    require(catalog == tags and set(cases).isdisjoint(previous) and
            original['sdk_versions'] == spec['sdk_versions'] and set(additions) == set(previous_sdks),
            'Incompatible event catalog, cases or clients')
    retained_tools(cases)
    combined = {}
    compatible = {}
    for sdk, new in additions.items():
        require(new['sdk'] == sdk and set(new['cases']) == set(cases), 'Incomplete tool stream run')
        combined[sdk] = {**previous_sdks[sdk], 'cases': {**previous_sdks[sdk]['cases'], **new['cases']}}
        if sdk.startswith('python-'):
            require(sorted(tags) == new['declared_events'] and set(new['compatible_reader']) == set(cases),
                    'Compatible reader omits a catalog event or capture')
            for name, read in new['compatible_reader'].items():
                expected = cases[name][2]
                require(read['error'] is None and len(read['events']) == len(expected), 'Truncated tool stream')
                for event, observed in zip(expected, read['events'], strict=True):
                    kind = event['type']
                    problem = baseline.changed_field(event, observed['value'])
                    require(kind in observed['declared_tags'] and problem is None,
                            f"{sdk}/{name} frame {event['sequence_number']} {kind}: "
                            f"model={observed.get('model')}, changed={problem}")
                    compatible.setdefault((kind, sdk), set()).add(name)
    table, counts = baseline.render(tags, {**previous, **cases}, spec['sdk_versions'], combined)
    rows = csv.DictReader(io.StringIO(table))
    result = io.StringIO(newline='')
    writer = csv.DictWriter(result, fieldnames=[*rows.fieldnames, 'compatible_reader_cases'], lineterminator='\n')
    writer.writeheader()
    for row in rows:
        names = compatible.get((row['event'], row['sdk']), ())
        writer.writerow({**row, 'compatible_reader_cases': ' '.join(sorted(names))})
    counts['additional_stock_requests'] = len(additions) * len(cases)
    counts['compatible_tool_requests'] = sum(len(s.get('compatible_reader', {})) for s in additions.values())
    return result.getvalue(), counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--sdk-plan', type=Path, help='Run the two captures with the installed SDKs')
    parser.add_argument('--output', type=Path, help='Destination for a fresh run')
    parser.add_argument('--summary', action='store_true')
    args = parser.parse_args()
    if bool(args.sdk_plan) != bool(args.output):
        parser.error('--sdk-plan and --output must be used together')
    folder = args.root / 'docs/evidence' / DIRECTORY
    sources = folder / 'sources.json'
    if args.sdk_plan:
        spec = json.loads(sources.read_bytes())
        _, cases = baseline.load_corpus(args.root, spec)
        data = replay(cases, spec['sdk_versions'], json.loads(args.sdk_plan.read_bytes()),
                      compatible_cases=tuple(cases))
        packed = gzip.compress(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                         separators=(',', ':')).encode(), compresslevel=9, mtime=0)
        table, counts = joined(args.root, data)
        reader = args.root / 'tools/serve_responses/compact_client.py'
        receipt = dict(parent_receipt_sha256=digest((args.root / 'docs/evidence' / baseline.DIRECTORY /
                                                     'receipt.json').read_bytes()),
                       sources_sha256=digest(sources.read_bytes()), observations_sha256=digest(packed),
                       python_actor_sha256=digest(Path(__file__).with_name('response_event_reader.py').read_bytes()),
                       node_actor_sha256=digest(Path(__file__).with_name('response_event_reader.mjs').read_bytes()),
                       reader_sha256=digest(reader.read_bytes()), matrix_sha256=digest(table.encode()),
                       model_starts=0, summary=counts)
        args.output.mkdir(parents=True, exist_ok=True)
        (args.output / 'observations.json.gz').write_bytes(packed)
        (args.output / 'matrix.csv').write_text(table)
        (args.output / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    else:
        receipt = json.loads((folder / 'receipt.json').read_bytes())
        checked_bytes(args.root / 'docs/evidence' / baseline.DIRECTORY / 'receipt.json',
                      receipt['parent_receipt_sha256'])
        checked_bytes(sources, receipt['sources_sha256'])
        packed = checked_bytes(folder / 'observations.json.gz', receipt['observations_sha256'])
        table, counts = joined(args.root, json.loads(gzip.decompress(packed)))
        require(table.encode() == checked_bytes(folder / 'matrix.csv', receipt['matrix_sha256']) and
                counts == receipt['summary'], 'Published tool-event matrix differs')
    print(json.dumps(counts, indent=2) if args.summary else table, end='\n' if args.summary else '')


if __name__ == '__main__':
    main()
