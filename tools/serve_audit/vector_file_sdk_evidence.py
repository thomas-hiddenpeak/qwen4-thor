"""Tie the six SDK file exchanges to the exact engine and ingress issued after qualification."""
from collections import Counter
import json

from tools.serve_audit.producer_sdk_evidence import capture, require
from tools.serve_audit.render_sdk_matrix import sha
from tools.serve_audit.vector_file_business import scenario
from tools.serve_audit.vector_file_handoff import source_document


class CapturedRoutes:
    """Resolve the path for each recorded SDK reply when replaying its business assertions."""

    def __init__(self, catalog):
        self.catalog = catalog

    def check(self, row, body, *, client):
        operation = self.catalog.match(row, client=client)
        require(operation is not None and row['reply'] == body, 'Unmatched vector file reply')
        return *operation, 'recorded'


def vector_file_packets(proof, wire, clients, catalog):
    doc = source_document()
    require(set(wire['sdks']) == set(clients) == set(proof['per_sdk']), 'Vector file SDK set differs')
    routes = CapturedRoutes(catalog)
    packets = []
    resources = set()
    for client in clients:
        calls = wire['sdks'][client]
        stream = iter(calls)
        hosted = client == 'python-3.55.1'
        business = scenario(client, lambda command: next(stream), doc, routes, generate=hosted)
        require(next(stream, None) is None, 'Unexpected extra vector file operations')
        observed = proof['per_sdk'][client]
        codes = Counter(str(call['wire']['status']) for call in calls)
        ids = {business['store'], business['file_id']}
        require(len(ids) == 2 and not ids.intersection(resources) and business['mode'] == 'resource'
                and (business['store'], business['file_id'], business['hosted']) ==
                    (observed['store'], observed['file'], observed['hosted'])
                and business['source'] == {'bytes': 493, 'sha256': proof['document_sha256']}
                and observed['requests'] == len(calls) and codes == observed['statuses']
                and codes['404'] == 2 and codes['409'] == 1 and set(codes) == {'200', '404', '409'},
                'SDK file identity, tenant isolation, conflict or operation count differs')
        if hosted:
            require(business['file_id'] == proof['hosted_file'] and proof['hosted_answer'].strip() == '628',
                    'Hosted file search cited another project document')
        resources.update(ids)
        packets.extend((client, call['wire']) for call in calls)
    chat = wire['independent_chat']
    row, = chat['requests']
    require(chat['sdk'] == 'python-3.55.1' and chat['mode'] == 'resource'
            and catalog.match(row, client=chat['sdk']) == ('POST', '/chat/completions')
            and row['status'] == 200 and row['reply']['choices'][0]['finish_reason'] == 'stop'
            and row['reply']['choices'][0]['message']['content'].strip() == proof['independent_chat'] == '42',
            'Independent Chat did not complete')
    packets.append((chat['sdk'], row))
    counts = Counter(str(row['status']) for _, row in packets)
    traces = {row['trace'] for _, row in packets}
    caps = wire['capabilities']
    require(caps == proof['capabilities'] and caps['status'] == 200 and caps['trace'] not in traces
            and caps['protocol'] == proof['protocol'] and len(resources) == 2 * len(clients)
            and '' not in traces and len(traces) == len(packets)
            and len(packets) + 1 == proof['requests'] and counts + Counter({'200': 1}) == proof['statuses'],
            'SDK traffic and the separate native capabilities probe do not reconcile')
    return packets, dict(counts)


def vector_file_campaign(directory, clients, catalog):
    receipt = directory/'delivery.json'
    delivery = json.loads(receipt.read_bytes())
    checks = delivery['evidence_sha256']
    proof = capture(directory/'native-tls.json', checks['native-tls.json'])
    wire_file = directory/'native-tls-wire.json'
    wire = capture(wire_file, checks['native-tls-wire.json'])
    capacity = capture(directory/'capacity.json', checks['capacity.json'])
    fixture = capture(directory/'sdk-fixture.json', checks['sdk-fixture.json'])
    release = delivery['publication']
    require(delivery['stage'] == 'stopped_default_and_operator_handoff' and release['status'] == 'PASS'
            and release['desired'] == 'STOPPED' and release['primary'] != release['fallback']
            and release['publication_revision'] > proof['registered_revision'] == delivery['previous_revision']
            and proof['status'] == 'PASS' and proof['model_starts'] == 1 and proof['ports_free']
            and proof['protected_unchanged'] and proof['protected_files'] == 20
            and (proof['guard']['status'], proof['guard']['child']) == ('COMPLETED', 0)
            and release['engine'] == proof['engine'] == capacity['candidate'] == fixture['candidate_engine_sha256']
            and proof['ingress'] == capacity['ingress'] and proof['protocol'] == capacity['protocol']
            and proof['wire_sha256'] == checks['native-tls-wire.json']
            and fixture['artifact_sources'] == proof['stock_sdk_source_sha256']
            and delivery['indexed_project_file']['document_sha256'] == proof['document_sha256'],
            'SDK exchange was not qualified on the engine and ingress in the published release')
    packets, statuses = vector_file_packets(proof, wire, clients, catalog)
    origin = dict(revision=release['publication_revision'], manifest=release['primary'], requests=len(packets),
        observed='qualified candidate before issuance', transport='native TLS, six stock SDKs and two private tenants',
        direct_http_controls=1, wire=str(wire_file.relative_to(directory.parent)), wire_sha256=sha(wire_file),
        receipt=str(receipt.relative_to(directory.parent)), receipt_sha256=sha(receipt))
    return 'vector-files', packets, statuses, origin
