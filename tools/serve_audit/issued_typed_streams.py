"""Index typed streams from already-issued interpreter and transcription campaigns."""
import csv
import hashlib
import io
import re

from .producer_sdk_evidence import issued_producer_campaigns, require
from .sdk_business_evidence import Catalog
from .transcription_sdk_evidence import issued_transcription_campaigns


SPEECH = ('POST', '/audio/transcriptions')
RESPONSES = ('POST', '/responses')
FORMATS = {SPEECH: 'transcription_events', RESPONSES: 'responses_events'}


def issued_exchanges(evidence, clients):
    speech = evidence / 'serve-transcription-discovery-20261128'
    for _, packets, origin in issued_transcription_campaigns(speech, clients):
        if origin['mode'] == 'sse':
            (sdk, request), = packets
            yield SPEECH, sdk, request, origin

    interpreter = evidence / 'serve-interpreter-output-discovery-20261128'
    for _, packets, origin in issued_producer_campaigns(interpreter, clients):
        submissions = [(sdk, request) for sdk, request in packets
                       if (request['method'], request['path']) == ('POST', '/v1/responses')]
        require(len(submissions) == 1, 'expected one streaming interpreter submission')
        sdk, request = submissions[0]
        yield RESPONSES, sdk, request, origin


def annotate(baseline, clients, exchanges):
    reader = csv.DictReader(io.StringIO(baseline))
    table = list(reader)
    cells = {(r['method'], r['path'], r['sdk']): r for r in table}
    require(len(cells) == len(table), 'duplicate method and version in the source matrix')
    catalog = Catalog(dict.fromkeys(key[:2] for key in cells))
    observed, traces, pairs = [], set(), set()
    previous_count = sum(bool(r['typed_device_stream']) for r in table)
    for route, sdk, wire, origin in exchanges:
        require(route in FORMATS and sdk == origin['sdk'] and sdk in clients and
                catalog.match(wire, client=sdk) == route and wire['status'] == 200,
                'stream differs from the recorded SDK or operation')
        trace = wire['trace']
        pair = (*route, sdk)
        require(re.fullmatch(r'req-[0-9a-f]{32}', trace) and trace not in traces
                and pair not in pairs and pair in cells, 'duplicate or missing stream identity')
        traces.add(trace)
        pairs.add(pair)
        row = cells[pair]
        formats = row['typed_device_stream'].split()
        if FORMATS[route] not in formats:
            row['typed_device_stream'] = ' '.join([*formats, FORMATS[route]])
        observed.append(dict(method=route[0], path=route[1], sdk=sdk, trace=trace,
                             revision=origin['revision'], capture=origin['wire'],
                             capture_sha256=origin['wire_sha256'], receipt=origin['receipt'],
                             receipt_sha256=origin['receipt_sha256']))
    require(pairs == {(*route, sdk) for route in FORMATS for sdk in clients},
            'missing issued stream method or version')
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=reader.fieldnames, lineterminator='\n')
    writer.writeheader()
    writer.writerows(table)
    updated = output.getvalue()
    count = sum(bool(r['typed_device_stream']) for r in table)
    receipt = dict(source_matrix_sha256=hashlib.sha256(baseline.encode()).hexdigest(),
                   matrix_sha256=hashlib.sha256(updated.encode()).hexdigest(),
                   typed_stream_pairs=count, newly_credited_pairs=count - previous_count,
                   reused_streams=observed, additional_model_starts=0, additional_sdk_requests=0)
    return updated, receipt
