"""Reconstruct Assistants stream coverage from the issued program and original HTTP bodies."""
import csv
import gzip
import hashlib
import io
import json

from .assistant_stream_business import ROUTES, verify
from .producer_sdk_evidence import require


def digest(data):
    return hashlib.sha256(data).hexdigest()


def annotate(baseline, clients, proof, package, actors):
    previous = list(csv.DictReader(io.StringIO(baseline)))
    cells = {(r['method'],r['path'],r['sdk']): r for r in previous}
    require(previous and len(cells) == len(previous) and len(clients) == 6 and set(actors) == set(clients),
            'missing SDK, operation, or source matrix')
    require(proof['baseline_sha256'] == digest(baseline.encode()) and
            proof['revision'] == package['publication_revision'] and proof['manifest'] == package['primary'] and
            proof['engine'] == package['engine'] and package['status'] == 'PASS',
            'stream campaign refers to another matrix or publication')
    device = proof['device']
    require(device['model_starts'] == 1 and device['sdk_requests'] == 30 and device['strict_samples'] > 0 and
            device['exit'] == 0 and device['ports_free'] and device['protected_files'] > 0 and
            device['lease_status'] == 'COMPLETED' and device['worker_reaped'], 'device business evidence is incomplete')
    pairs, trace_ids, resource_ids, observations = set(), set(), set(), []
    before = sum(bool(r['typed_device_stream']) for r in previous)
    for sdk in sorted(clients):
        entry = actors[sdk]
        actor = entry['sdk_result']
        require(actor['sdk'] == sdk and actor['revision'] == proof['revision'] and len(entry['http']) == 5,
                'actor or actual tool result differs')
        require(actor['error']['code'] == 'object_not_found',
                'peer response did not preserve the tenant isolation error')
        packets = []
        for row in entry['http']:
            req, reply = row['request'].encode(), row['response'].encode()
            require(digest(req) == row['request_sha256'] and digest(reply) == row['response_sha256'],
                    'original HTTP body digest differs')
            packets.append((req,reply))
        receipts = verify(actor, packets)
        new_traces = {r['trace'] for r in actor['requests']}
        new_ids = {actor['assistant'], receipts[0]['thread'], receipts[0]['run'], receipts[2]['run'],
                   actor['streams'][0]['run']['required_action']['submit_tool_outputs']['tool_calls'][0]['id']}
        require(len(new_ids) == 5 and not resource_ids.intersection(new_ids) and not trace_ids.intersection(new_traces),
                'actors reused a request, tool call or application resource')
        resource_ids.update(new_ids)
        trace_ids.update(new_traces)
        for receipt in receipts:
            key = (receipt['method'],receipt['path'],sdk)
            require(key in cells and key not in pairs and cells[key]['sdk_access'] == 'resource',
                    'duplicate or unbound named Assistants stream')
            fields = cells[key]['typed_device_stream'].split()
            if 'assistant_run_events' not in fields:
                cells[key]['typed_device_stream'] = ' '.join([*fields,'assistant_run_events'])
            pairs.add(key)
            observations.append(receipt)
    require(pairs == {('POST',path,sdk) for path in ROUTES for sdk in clients} and len(trace_ids)==30,
            'missing Assistants stream operation or request')
    text = io.StringIO(newline='')
    writer = csv.DictWriter(text,fieldnames=list(previous[0]),lineterminator='\n')
    writer.writeheader()
    writer.writerows(previous)
    table = text.getvalue()
    after = sum(bool(r['typed_device_stream']) for r in previous)
    return table, dict(matrix_sha256=digest(table.encode()),typed_stream_pairs=after,
                       new_assistant_stream_pairs=after-before,assistant_streams=observations,
                       sdk_requests=len(trace_ids),typed_events=sum(r['events'] for r in observations))


def published(evidence, directory, baseline, clients):
    capture = directory/'wire.json.gz'
    proof = json.loads((directory/'assistant-streams.json').read_bytes())
    require(proof['wire_sha256'] == digest(capture.read_bytes()), 'Assistants wire archive differs')
    release = evidence / proof['release_receipt']
    require(release.resolve().is_relative_to(evidence.resolve()) and digest(release.read_bytes()) == proof['release_sha256'],
            'issued release receipt differs')
    package = json.loads(release.read_bytes())['publication']
    actors = json.loads(gzip.decompress(capture.read_bytes()))
    table, coverage = annotate(baseline,clients,proof,package,actors)
    require(proof['coverage'] == coverage, 'published Assistants coverage differs')
    return table, coverage
