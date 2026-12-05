"""Reconstruct SDK streaming coverage, distinguishing typed events, generic events and bytes."""
import base64
import csv
import gzip
import io
import json
from pathlib import Path

from .agent_registry_business import GENERIC
from .environment_sdk_evidence import environment_campaign
from .producer_sdk_evidence import require
from .sdk_business_evidence import Catalog
from .session_speech_business import CREATE, SPEECH, SUBSCRIBE, digest, frames, verify_protocol


def streaming_operations(document):
    return {(method.upper(), path.removeprefix('/v1')): sorted(
                status for status, response in operation['responses'].items()
                if 'text/event-stream' in response.get('content', {}))
            for path, methods in document['paths'].items() for method, operation in methods.items()
            if isinstance(operation, dict) and any('text/event-stream' in response.get('content', {})
                for response in operation.get('responses', {}).values())}


def subscriptions(evidence, clients):
    directory = evidence / 'serve-environment-sdk-20261130'
    _, packets, _, origin = environment_campaign(directory, clients, Catalog.published())
    records = {}
    for sdk, wire in packets:
        if wire['mime'] != 'text/event-stream':
            continue
        require(wire['method'] == 'GET' and wire['schema'] == SUBSCRIBE and sdk not in records,
                'unexpected or duplicate archived Agent subscription')
        raw = base64.b64decode(wire['sse_base64'], validate=True)
        events = frames(raw, identified=True)
        completed, = (e for e in events if e['type'] == 'agent.session.turn.completed')
        records[sdk] = dict(trace=wire['trace'], events=len(events), sha256=digest(raw),
                            session=events[-1]['session']['id'], turn=completed['turn_id'])
    require(set(records) == set(clients), 'missing original Agent subscriptions')
    return records, origin


def decoded_packets(entry):
    packets = []
    for row in entry['http']:
        req, reply = (base64.b64decode(row[k], validate=True) for k in ('request', 'response'))
        require(digest(req) == row['request_sha256'] and digest(reply) == row['response_sha256'],
                'original SDK body digest differs')
        packets.append((req, reply))
    return packets


def annotate(baseline, clients, actors, publication, old_events, document):
    reader = csv.DictReader(io.StringIO(baseline))
    fields = reader.fieldnames
    modes = ('typed_device_stream', 'generic_device_stream', 'device_byte_stream')
    require(fields and not any(k in fields for k in modes[1:]), 'expected the original SDK matrix')
    fields = [*fields, *modes[1:]]
    rows = [{**row, modes[1]: '', modes[2]: ''} for row in reader]
    cells = {(row['method'], row['path'], row['sdk']): row for row in rows}
    require(len(cells) == len(rows) and len(clients) == len(set(clients)) == 6 and
            set(clients) == set(old_events) == set(actors), 'SDK versions or baseline identities differ')
    traces, sessions, turns = set(), set(), set()
    business = []
    for sdk in sorted(clients):
        entry = actors[sdk]
        actor = entry['sdk_result']
        require(actor['sdk'] == sdk, 'original turn belongs to another SDK')
        receipt = verify_protocol(actor, decoded_packets(entry), publication, control=sdk == 'python-3.55.1')
        business.append(receipt)
        old = old_events[sdk]
        for row in [old, receipt]:
            require(row['session'] not in sessions and row['turn'] not in turns,
                    'a live and archived Agent turn or session was reused')
            sessions.add(row['session'])
            turns.add(row['turn'])
        observed = [r['trace'] for r in actor['requests']] + [old['trace']]
        require(len(observed) == len(set(observed)) and not traces.intersection(observed),
                'a stream or request was attributed twice')
        traces.update(observed)
        for method, path in [('GET', SUBSCRIBE), ('POST', CREATE), ('POST', SPEECH)]:
            cell = cells[method, path, sdk]
            is_speech = path == SPEECH
            expect_resource = is_speech or sdk not in GENERIC
            require(cell['sdk_access'] == ('resource' if expect_resource else 'generic') and
                    all(not cell[k] for k in modes), 'recorded SDK method or previous stream evidence differs')
            if is_speech:
                cell['device_byte_stream'] = 'speech_sse_audio'
            else:
                cell[modes[0] if expect_resource else modes[1]] = 'agent_session_events'
    require(len(traces) == 31 and len(sessions) == len(turns) == 12, 'incomplete device business')
    advertised = streaming_operations(document)
    methods = {(m, p) for m, p, _ in cells}
    contracted = sorted(methods.intersection(advertised))
    witnessed = {(m, p, s) for (m, p, s), row in cells.items() if any(row[k] for k in modes)}
    expected = {(m, p, s) for m, p in contracted for s in clients}
    require(witnessed == expected, 'published SDK SSE methods and observed streams differ')
    out = io.StringIO(newline='')
    writer = csv.DictWriter(out, fieldnames=fields, lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    table = out.getvalue()
    return table, dict(matrix_sha256=digest(table.encode()),
                       sdk_sse_methods=[dict(method=m, path=p, statuses=advertised[m, p]) for m, p in contracted],
                       separate_routes=[dict(method=m, path=p) for m, p in sorted(advertised.keys() - methods)],
                       sdk_stream_pairs=len(witnessed), typed_stream_pairs=sum(bool(r[modes[0]]) for r in rows),
                       generic_stream_pairs=sum(bool(r[modes[1]]) for r in rows),
                       byte_stream_pairs=sum(bool(r[modes[2]]) for r in rows),
                       archived_subscriptions=old_events, live=business)



# This projection can also be regenerated from the pinned 5 MB upstream specification with
# python -m tools.serve_audit.beta_stream_evidence /path/to/openapi.json.
OFFICIAL_SSE_SHA256 = 'b0bf8e7c64b087b721cc844c9bf16fb7abd2769c3c472dbd7e98fb6dbf72e943'


def official_matrix(direct, document, operations, beta_records, clients):
    from . import beta_stream_evidence as beta
    canonical = json.dumps(operations, sort_keys=True, separators=(',', ':')).encode()
    require(digest(canonical) == OFFICIAL_SSE_SHA256, 'frozen official SSE catalogue differs')
    official = {(r['method'], r['path']): r['statuses'] for r in operations}
    shipped = streaming_operations(document)
    reader = csv.DictReader(io.StringIO(direct))
    fields = [*reader.fieldnames, 'official_sse_status']
    rows = [dict(r, official_sse_status='') for r in reader]
    cells = {(r['method'], r['path'], r['sdk']): r for r in rows}
    methods = {key[:2] for key in cells}
    require(len(official) == len(operations) and official.keys() <= methods, 'official SSE outside the method matrix')
    live_methods = official.keys() - beta.MEDIA
    selected = {beta.CREATE, beta.READ}
    require(shipped.keys() & methods == live_methods - selected and
            all(shipped[op] == official[op] for op in shipped.keys() & methods),
            'issued and official SDK SSE declarations differ')
    for method, path in selected:
        direct_path = path.partition('?')[0]
        operation = document['paths']['/v1' + direct_path][method.lower()]
        selectors = [p for p in operation.get('parameters', []) if p.get('name') == 'beta' and p.get('in') == 'query']
        require(len(selectors) == 1 and selectors[0].get('required', False) is False and
                selectors[0]['schema'] == dict(type='string', enum=['true']) and
                shipped[method, direct_path] == official[method, path], 'issued Beta query selector differs')
    seen, traces = set(), set()
    modes = ('typed_device_stream', 'generic_device_stream', 'device_byte_stream')
    for row in beta_records:
        key = row['method'], row['path'], row['sdk']
        require(key[:2] in selected and key[2] in clients and key not in seen and row['trace'] not in traces,
                'duplicate or unrecognised completed Beta stream')
        seen.add(key)
        traces.add(row['trace'])
        cell = cells[key]
        named = cell['sdk_access'] == 'resource'
        require(named == (key[2] not in GENERIC) and not any(cell[f] for f in modes),
                'Beta SDK method classification differs')
        cell[modes[0] if named else modes[1]] = 'beta_responses_events'
    require(seen == {(*route, sdk) for route in selected for sdk in clients},
            'missing Beta SDK selector or version')
    for key, cell in cells.items():
        route = key[:2]
        count = sum(bool(cell[field]) for field in modes)
        require(count == int(route in live_methods), 'completed SDK streams differ from official executable methods')
        if route in official:
            cell['official_sse_status'] = 'awaiting_media_backend' if route in beta.MEDIA else 'verified'
    out = io.StringIO(newline='')
    writer = csv.DictWriter(out, fieldnames=fields, lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    table = out.getvalue()
    return table, dict(matrix_sha256=digest(table.encode()), sdk_stream_pairs=sum(r['official_sse_status']=='verified' for r in rows),
                       official_sdk_sse_methods=len(official), verified_sdk_sse_methods=len(live_methods),
                       official_stream_pairs=sum(bool(r['official_sse_status']) for r in rows),
                       deferred_stream_pairs=sum(r['official_sse_status']=='awaiting_media_backend' for r in rows),
                       typed_stream_pairs=sum(bool(r[modes[0]]) for r in rows),
                       generic_stream_pairs=sum(bool(r[modes[1]]) for r in rows),
                       byte_stream_pairs=sum(bool(r[modes[2]]) for r in rows),
                       deferred_sse_methods=[dict(method=m, path=p) for m, p in sorted(beta.MEDIA)])


def published(evidence, directory, baseline, clients):
    proof = json.loads((directory / 'session-speech.json').read_bytes())
    require(digest(baseline.encode()) == proof['baseline_sha256'], 'source matrix hash differs')
    relative = Path(proof['release_receipt'])
    release = evidence / relative
    require(not relative.is_absolute() and release.resolve().is_relative_to(evidence.resolve()) and
            digest(release.read_bytes()) == proof['release_sha256'], 'issued receipt hash differs')
    package = json.loads(release.read_bytes())['publication']
    require(package['status'] == 'PASS' and package['desired'] == 'STOPPED' and
            (package['publication_revision'], package['primary'], package['engine']) ==
            (proof['revision'], proof['manifest'], proof['engine']), 'device release identity differs')
    device = proof['device']
    require(device['starts'] == 1 and device['sdk_requests'] == 25 and device['exit'] == 0 and
            device['lease_status'] == 'COMPLETED' and device['worker_reaped'] and device['samples'] > 0 and
            device['ports_free'] and device['protected_files'] == 20, 'incomplete model or lease evidence')
    capture = (directory / 'wire.json.gz').read_bytes()
    schema = gzip.decompress((directory / 'issued-openapi.json.gz').read_bytes())
    require(digest(capture) == proof['wire_sha256'] and digest(schema) == proof['openapi_sha256'],
            'original requests, responses or issued schema differ')
    existing, origin = subscriptions(evidence, clients)
    require(origin == proof['subscription_source'], 'archived event subscription release differs')
    direct, coverage = annotate(baseline, clients, json.loads(gzip.decompress(capture)),
                                package, existing, json.loads(schema))
    snapshot = (directory / 'capture-25-source.json.gz').read_bytes()
    require(digest(snapshot) == proof['capture_source_sha256'] and
            {p: digest(v.encode()) for p, v in json.loads(gzip.decompress(snapshot)).items()} == proof['source'],
            'original free-text capture source differs')
    from .agent_stream_quality import outcomes
    follow = proof['quality']
    follow_blob = (directory / 'agent-quality-wire.json.gz').read_bytes()
    require((follow['revision'], follow['manifest'], follow['engine']) ==
            (proof['revision'], proof['manifest'], proof['engine']) and
            follow['first_result'] == device['source_sha256'] and follow['first_plan'] == device['plan_sha256'] and
            follow['starts'] == 1 and follow['sdk_requests'] == 3 and follow['exit'] == 0 and follow['ports_free'] and
            follow['samples'] > 0 and follow['protected_files'] == 20 and follow['worker_reaped'] and
            follow['lease_status'] == 'COMPLETED' and digest(follow_blob) == follow['wire_sha256'],
            'structured follow-up lease, captured source or release differs')
    corrected = {}
    for sdk, data in json.loads(gzip.decompress(follow_blob)).items():
        pair, = decoded_packets(data)
        corrected[sdk] = dict(actor=data['sdk_result'], packets=pair)
    require(outcomes(coverage['live'], package, corrected) == follow['outcomes'],
            'original free-text result or structured follow-up differs')
    from . import beta_stream_evidence as beta
    from .render_sdk_matrix import CATALOG
    supplement = proof['beta']
    beta_capture = (directory / 'beta-wire.json.gz').read_bytes()
    beta_source = Path(supplement['release_receipt'])
    beta_release = evidence / beta_source
    require(not beta_source.is_absolute() and beta_release.resolve().is_relative_to(evidence.resolve()) and
            digest(beta_release.read_bytes()) == supplement['release_sha256'] and
            digest(beta_capture) == supplement['wire_sha256'], 'Beta release or SDK capture differs')
    beta_pub = json.loads(beta_release.read_bytes())['publication']
    require(beta_pub['status'] == 'PASS' and beta_pub['desired'] == 'STOPPED' and
            (beta_pub['publication_revision'], beta_pub['primary'], beta_pub['engine']) ==
            (supplement['revision'], supplement['manifest'], supplement['engine']), 'Beta package identity differs')
    d = supplement['device']
    require(d['starts'] == 1 and d['sdk_requests'] == 10 and d['exit'] == 0 and d['samples'] > 0 and
            d['lease_status'] == 'COMPLETED' and d['worker_reaped'] and d['ports_free'] and
            d['protected_files'] == 20 and d['auxiliary_cleanup_failures'] == 0,
            'incomplete Beta device campaign')
    records, origin = beta.combined(evidence, clients, json.loads(gzip.decompress(beta_capture)), beta_pub)
    require(origin == supplement['archived'] and records == supplement['observations'] and
            proof['official']['commit'] == '926a7b8133226630bac025350e84b0ca5c31d45a' and
            proof['official']['sha256'] == json.loads(CATALOG.read_bytes())['official_openapi_sha256'],
            'Beta evidence source or pinned upstream contract differs')
    table, full = official_matrix(direct, json.loads(schema), proof['official']['operations'], records, clients)
    require({**coverage, **full} == proof['coverage'], 'published SDK stream coverage differs')
    return table, proof['coverage']
