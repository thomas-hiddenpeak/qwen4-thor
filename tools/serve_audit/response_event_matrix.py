"""Rebuild per-event Responses SDK coverage from retained Thor streams."""
import argparse
import csv
import gzip
import io
import json
import tarfile
from collections import Counter, defaultdict
from pathlib import Path

from .sdk_error_evidence import checked_bytes, digest
from .speech_pressure_matrix import require

DIRECTORY = 'serve-responses-event-coverage-20261209'
TERMINALS = {'response.completed', 'response.incomplete', 'response.failed', 'error'}
LIFECYCLE = (TERMINALS - {'error'}) | {'response.created', 'response.queued', 'response.in_progress'}


def frames(body):
    """Read complete named SSE frames, including multiline data and comments."""
    text = body.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
    require(text.endswith('\n\n'), 'Truncated event-stream')
    result = []
    for block in text.split('\n\n'):
        name, data = None, []
        for line in block.split('\n'):
            field, _, value = line.partition(':')
            value = value.removeprefix(' ')
            if field == 'event':
                name = value
            if field == 'data':
                data.append(value)
        if data:
            event = json.loads('\n'.join(data))
            require(isinstance(event, dict) and event.get('type') == name and name,
                    'Named SSE frame disagrees with its JSON type')
            result.append(event)
    return result


def verify_stream(events):
    """All corpus entries start at cursor zero and end at a real terminal frame."""
    require(events and events[0]['type'] == 'response.created', 'Missing response.created')
    rid = events[0]['response']['id']
    require(isinstance(rid, str) and rid.startswith('resp_'), 'Missing response ID')
    owners = {}
    for seq, event in enumerate(events):
        kind = event['type']
        require(type(event.get('sequence_number')) is int and event['sequence_number'] == seq,
                'Out-of-order or missing sequence number')
        require((kind in TERMINALS) == (seq == len(events) - 1), 'Missing or premature terminal')
        if kind in LIFECYCLE:
            require(isinstance(event.get('response'), dict), 'Missing lifecycle response')
        if 'response' in event:
            response = event['response']
            require(response['id'] == rid, 'Stream switched responses')
            if kind in TERMINALS:
                require(kind == 'response.' + response['status'], 'Wrong response terminal status')
        if kind == 'response.output_item.added':
            index, item_id = event['output_index'], event['item']['id']
            require(type(index) is int and index >= 0 and index not in owners and item_id
                    and item_id not in owners.values(), 'Duplicate or invalid output item')
            owners[index] = item_id
        if 'item_id' in event or kind == 'response.output_item.done':
            item_id = event['item']['id'] if kind == 'response.output_item.done' else event['item_id']
            require(owners.get(event.get('output_index')) == item_id and item_id,
                    'Event refers to a different output item')
    return rid


def load_corpus(root, spec):
    audit = json.loads(checked_bytes(root / spec['catalog'], spec['catalog_sha256']))
    tags = [entry['tag'] for entry in audit['groups']['response_event']]
    require(tags and len(tags) == len(set(tags)), 'Invalid official event catalog')
    cases = {}
    for capture in spec['captures']:
        path = root / 'docs/evidence' / capture['path']
        raw = checked_bytes(path, capture['sha256'])
        if 'member' in capture:
            with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
                raw = archive.extractfile(capture['member']).read()
        elif path.suffix == '.gz':
            raw = gzip.decompress(raw)
        if 'receipt' in capture:
            receipt = root / 'docs/evidence' / capture['receipt']
            signed = json.loads(checked_bytes(receipt, capture['receipt_sha256']))
            for field in capture['receipt_field']:
                signed = signed[field]
            require(digest(raw) == signed, 'Event capture differs from the device receipt')
        if 'field' in capture:
            value = json.loads(raw)
            for step in capture['field']:
                value = value[step]
            if capture['format'] == 'wire':
                raw = value.encode('utf-8')
            else:
                require(capture['format'] in {'journal_events', 'sdk_events'},
                        'Unknown capture format')
                raw = b''.join(('event: ' + row['type'] + '\ndata: ' +
                                json.dumps(row, ensure_ascii=False, separators=(',', ':')) +
                                '\n\n').encode() for row in value)
        require(digest(raw) == capture['sse_sha256'], 'Selected stream bytes changed')
        events = frames(raw)
        verify_stream(events)
        require({e['type'] for e in events} <= set(tags), 'Uncatalogued Responses event')
        name = capture['name']
        require(name not in cases, 'Duplicate capture name')
        cases[name] = (capture['format'], raw, events)
    return tags, cases


def changed_field(sent, received, location='$'):
    """Report the first changed transmitted field, ignoring SDK-added defaults."""
    if isinstance(sent, dict) and isinstance(received, dict):
        for key, value in sent.items():
            if key not in received:
                return location + '.' + key
            mismatch = changed_field(value, received[key], location + '.' + key)
            if mismatch:
                return mismatch
        return None
    if isinstance(sent, list) and isinstance(received, list):
        if len(sent) != len(received):
            return location
        for i, (left, right) in enumerate(zip(sent, received)):
            mismatch = changed_field(left, right, f'{location}[{i}]')
            if mismatch:
                return mismatch
        return None
    # JSON has one number type. Exact numeric equality also rejects rounded large integers.
    if type(sent) in (int, float) and type(received) in (int, float):
        return None if sent == received else location
    if type(sent) is not type(received) or sent != received:
        return location
    return None


def verify_compact_reader(original, result):
    require(result['error'] is None and len(result['events']) == len(original),
            'Compaction reader lost part of the response')
    progress = [e for e in original if e['type'] == 'response.compaction.compacting']
    require(len(progress) == 1, 'Expected one compaction operation in this recording')
    owner = progress[0]['output_index']
    for sent, received in zip(original, result['events'], strict=True):
        kind = sent['type']
        require(changed_field(sent, received['value']) is None and kind in received['declared_tags'],
                'Compaction reader lost fields or returned a fallback event')
        if kind in {'response.output_item.added', 'response.output_item.done'}:
            if sent['output_index'] == owner:
                require(received['item_type']['declared_tags'] == ['compaction'],
                        'Compaction item was read as an unrelated SDK type')
        if kind == 'response.completed':
            require(received['output_types'][owner]['declared_tags'] == ['compaction'] and
                    sent['response']['output'][owner]['id'] == progress[0]['item_id'],
                    'Terminal compaction output differs from the streamed item')


def render(tags, cases, sdks, observations):
    require(set(observations) == set(sdks) and len(set(sdks)) == len(sdks),
            'SDK roster differs from the pinned versions')
    coverage = defaultdict(set)
    counts = Counter()
    for sdk in sdks:
        actor = observations[sdk]
        require(actor['sdk'] == sdk and set(actor['cases']) == set(cases),
                'Missing SDK identity or captured response')
        for case, (source, _, expected) in cases.items():
            observed = actor['cases'][case]
            received, error = observed['events'], observed['error']
            exception = error is not None
            require(not exception or (expected[-1]['type'] == 'error' and error['api_error']),
                    'SDK failed before the captured error frame')
            require(len(received) + int(exception) == len(expected), 'SDK stream ended early')
            for sent, read in zip(expected, received):
                kind = sent['type']
                value = read['value']
                require(value['type'] == kind and value['sequence_number'] == sent['sequence_number'],
                        'SDK changed event type or sequence')
                mismatch = changed_field(sent, value)
                if mismatch:
                    mode = 'field_changed:' + mismatch
                elif sdk.startswith('node-'):
                    mode = 'js_object'
                elif not read.get('model'):
                    mode = 'mapping'
                else:
                    mode = 'declared_model' if kind in read['declared_tags'] else 'fallback_model'
                coverage[kind, sdk].add((case, source, mode))
                counts['sdk_frames'] += 1
            if exception:
                last = expected[-1]
                detail = (error.get('code') == last.get('code') and
                          error.get('message') == last.get('message'))
                mode = 'api_exception' if detail else 'api_exception_without_wire_details'
                coverage['error', sdk].add((case, source, mode))
                counts['sdk_exceptions'] += 1
        if sdk.startswith('python-'):
            verify_compact_reader(cases['compaction'][2], actor['compact_reader'])
            counts['compact_reader_requests'] += 1
    target = io.StringIO(newline='')
    writer = csv.writer(target, lineterminator='\n')
    writer.writerow(['event', 'sdk', 'wire_cases', 'sdk_capture_cases', 'journal_cases',
                     'reader_outcomes'])
    for tag in tags:
        for sdk in sdks:
            seen = sorted(coverage.get((tag, sdk), ()))
            columns = [' '.join(sorted({case for case, mode, _ in seen if mode == source}))
                       for source in ('wire', 'sdk_events', 'journal_events')]
            writer.writerow([tag, sdk, *columns, ' '.join(sorted({r for _, _, r in seen}))
                             or 'no_capture'])
    counts['captured_event_types'] = len({tag for tag, _ in coverage})
    counts['event_types'] = len(tags)
    counts['case_requests'] = len(sdks) * len(cases)
    counts['source_events'] = sum(len(events) for _, _, events in cases.values())
    counts['cells_with_capture'] = len(coverage)
    return target.getvalue(), dict(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--summary', action='store_true')
    args = parser.parse_args()
    directory = args.root / 'docs/evidence' / DIRECTORY
    receipt = json.loads((directory / 'receipt.json').read_bytes())
    spec = json.loads(checked_bytes(directory / 'sources.json', receipt['sources_sha256']))
    tags, cases = load_corpus(args.root, spec)
    observations = checked_bytes(directory / 'sdk-observations.json.gz', receipt['observations_sha256'])
    table, summary = render(tags, cases, spec['sdk_versions'], json.loads(gzip.decompress(observations)))
    require(table.encode() == checked_bytes(directory / 'matrix.csv', receipt['matrix_sha256'])
            and summary == receipt['summary'],
            'Rebuilt event matrix differs from receipt')
    print(json.dumps(summary, indent=2) if args.summary else table, end='\n' if args.summary else '')


if __name__ == '__main__':
    main()
