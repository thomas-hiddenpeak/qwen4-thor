"""Index the issued vector batch contract from the original six SDK transports."""
from collections import Counter
from contextlib import contextmanager
import hashlib
import json
import re

from .producer_sdk_evidence import capture, require
from .render_sdk_matrix import sha
from .vector_batch_cancel_business import (BatchClient, cancel_scenario, control_search,
                                           upload_sources)
from .vector_batch_handoff import VARY, documents

LEAD = 'python-3.55.1'


@contextmanager
def replay(sdk, packets):
    remaining = iter(packets)
    def send(_):
        packet = next(remaining, None)
        require(packet is not None, 'Missing vector batch SDK exchange')
        return packet
    yield BatchClient(sdk, send)
    require(next(remaining, None) is None, 'Unexpected extra vector batch SDK exchange')


def check_controls(calls, settled, control_path, submitted):
    target = '/v1/vector_stores/' + settled['vector_store_id'] + '/file_batches/' + settled['id']
    expected = [('GET',target,None,None), ('POST',target+'/cancel',None,None),
                ('GET',target,'python','99.0.0'), ('POST','/v1'+control_path,None,None)]
    require(len(calls) == len(expected), 'Wrong standard control count')
    for index, (packet, match) in enumerate(zip(calls, expected)):
        row = packet['wire']
        require((row['method'],row['path'],row['sdk_language'],row['sdk_version']) == match
                and row['mime'] == 'application/json' and row['status'] == 200 and row['role'] == 'owner'
                and row['reply']['object'] == 'vector_store.file_batch'
                and VARY <= {h.strip().lower() for h in row['vary'].split(',')},
                'Incorrect raw HTTP path, client selector or representation')
        if index < 3:
            require(row['reply'] == dict(settled, object='vector_store.file_batch')
                    and row['body'] is None and row['request_bytes'] == 0, 'Standard view changed the original batch')
        else:
            require(row['body'] == submitted and row['request_bytes'] > 0, 'Independent ingestion used another source')
    return calls[-1]['wire']['reply']


def vector_batch_packets(proof, wire, summaries, clients, catalog, contract=None):
    labels = set(clients) | {'setup','control','standard','peer-chat'}
    require(set(wire) == labels and set(proof['execution']) == set(clients)
            and set(proof['capture_sha256']) == {k+'-observed.jsonl' for k in labels},
            'Vector batch actor or captured transport missing')
    records = {v['request_id']:v for v in summaries}
    sdk_packets = []
    seen = set()
    for label, packets in wire.items():
        sdk = ('standard' if label == 'standard' else label if label in clients else LEAD)
        client = None if sdk == 'standard' else sdk
        raw = b''.join((json.dumps(p['wire'],ensure_ascii=False,separators=(',',':'))+'\n').encode() for p in packets)
        require(hashlib.sha256(raw).hexdigest() == proof['capture_sha256'][label+'-observed.jsonl'],
                'Native wire differs from the captured SDK or direct HTTP transport')
        for packet in packets:
            row = packet['wire']
            trace = row['trace']
            body = row['reply']
            require(trace in records and trace not in seen, 'Missing or reused vector batch request identity')
            seen.add(trace)
            rec = records[trace]
            method = catalog.match(row, client=client)
            digest = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False,
                                               separators=(',',':')).encode()).hexdigest()
            role = 'peer' if label == 'peer-chat' else row['role']
            require(method and (rec['method'],rec['route']) == method and rec['stage'] == 'device'
                    and (rec['sdk'],rec['client'],rec['http'],rec['decoded_response_sha256']) ==
                    (sdk,role,row['status'],digest), 'Different method, tenant, SDK, status or body')
            if row['mime'] == 'application/json':
                require(rec['verdict'] == 'valid', 'JSON representation was not validated')
                if contract:
                    checked = contract.check_sdk(row,body,client=client) if client else contract.check(row,body)
                    require(checked[:2] == method, 'OpenAPI operation differs from the recorded path')
            else:
                require(method == ('GET','/files/{file_id}/content') and rec['verdict'] == 'binary'
                        and row['mime'] == 'application/octet-stream', 'Wrong original file transport')
            if client:
                sdk_packets.append((client,row))
    require(len(seen) == len(summaries) == proof['runtime']['requests'] and set(records) == seen,
            'Unaccounted vector batch requests')
    contents = documents()
    release, = (name for name in contents if name.startswith('q4t-release-'))
    with replay(LEAD,wire['setup']) as setup:
        files = upload_sources(setup,contents)
        store = setup.call('store','create','POST','/vector_stores',params={'name':'Publication control'})['id']
    require(proof['inputs'] == dict(files=files,control=store), 'Original project files or control store differ')
    batches, stores = set(), {store}
    settled = None
    for sdk in clients:
        with replay(sdk,wire[sdk]) as client:
            result = cancel_scenario(client,files,store,wait=lambda _:None)
        witness = proof['execution'][sdk]
        claim = witness['claim']
        batch = result['batch']
        require(batch not in batches and result['store'] not in stores and
                (claim['sdk'],claim['state'],claim['batch'],claim['store']) == (sdk,'running',batch,result['store'])
                and claim['attempts'] >= 1 and claim['revision'] >= 1
                and claim['file'] in {v['id'] for v in files.values()}
                and re.fullmatch(r'[a-f0-9]{64}',claim['source_sha256']), 'Effective batch ownership differs')
        batches.add(batch)
        stores.add(result['store'])
        rows = [p['wire'] for p in wire[sdk]]
        created, = (row for row in rows if row['trace'] == claim['trace'])
        cancels = [row for row in rows if row['path'].endswith('/cancel') and row['status'] == 200]
        require(created['method'] == 'POST' and created['path'].endswith('/file_batches') and created['reply']['id'] == batch
                and [row['trace'] for row in cancels] == [witness['first_cancel'],witness['repeat_cancel']]
                and cancels[0]['reply']['file_counts']['in_progress'] > 0
                and result['counts'] == witness['terminal'] == dict(in_progress=0,completed=0,failed=0,cancelled=2,total=2),
                'Cancellation did not settle the observed active files')
        if sdk == LEAD:
            settled = cancels[-1]['reply']
    require(settled is not None, 'Missing standard view of the lead SDK receipt')
    with replay(LEAD,wire['control']) as client:
        control = control_search(client,store,files,release,proof['issued_revision_at_test'],generate=True,
            standard_create=lambda path,params:check_controls(wire['standard'],settled,path,params),wait=lambda _:None)
    require(control == proof['control'] and control['batch'] not in batches
            and control['answer'] == str(proof['issued_revision_at_test']), 'File search returned another publication')
    chat, = wire['peer-chat']
    row = chat['wire']
    choice, = row['reply']['choices']
    require(catalog.match(row,client=LEAD) == ('POST','/chat/completions') and row['status'] == 200
            and choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == '42'
            and proof['independent_chat'] == dict(answer='42',request_id=row['trace']),
            'Independent client Chat or its trace changed')
    require(len(sdk_packets) == proof['sdk_calls'] and len(wire['standard']) == proof['standard_http_calls'],
            'Raw HTTP controls were attributed to an SDK')
    return sdk_packets, dict(Counter(str(row['status']) for _,row in sdk_packets))


def vector_batch_campaign(directory, clients, catalog):
    receipt = directory/'delivery.json'
    delivery = json.loads(receipt.read_bytes())
    checks = delivery['evidence_sha256']
    proof = capture(directory/'candidate.json',checks['candidate.json'])
    summaries = capture(directory/'candidate-requests.json',checks['candidate-requests.json'])
    capacity = capture(directory/'capacity.json',checks['capacity.json'])
    managed = capture(directory/'managed.json',checks['managed.json'])
    pub = delivery['publication']
    runtime = proof['runtime']
    guard = proof['lease']
    require(delivery['stage'] == 'stopped_default_and_operator_handoff' and pub['status'] == 'PASS'
            and pub['desired'] == 'STOPPED' and pub['model_starts'] == 0 and pub['primary'] != pub['fallback']
            and pub['publication_revision'] > delivery['previous_revision'] == proof['issued_revision_at_test']
            and proof['status'] == runtime['status'] == managed['status'] == 'PASS'
            and pub['engine'] == proof['candidate_engine'] == capacity['candidate']
            and proof['candidate_ingress'] == capacity['ingress'] == delivery['cancelled_vector_batches']['ingress']
            and proof['protocol'] == capacity['protocol'] == delivery['cancelled_vector_batches']['protocol']
            and all(pub[k] == managed['packages'][k]['manifest'] for k in ('primary','fallback'))
            and proof['requests_sha256'] == checks['candidate-requests.json'] and runtime['starts'] == 1
            and runtime['ports_free'] and runtime['unchanged_default'] and runtime['model_exit'] == 0
            and guard['status'] == 'COMPLETED' and guard['backend'] == 'nvml' and guard['released']
            and guard['inherited'] and guard['nvml_ok'] > 0,
            'Device exchanges differ from the subsequently issued engine, ingress or service packages')
    path = directory/'sdk-wire.json'
    packets, codes = vector_batch_packets(proof,json.loads(path.read_bytes()),summaries,clients,catalog)
    source = dict(revision=pub['publication_revision'],manifest=pub['primary'],requests=len(packets),
                  direct_http_controls=proof['standard_http_calls'],observed='qualified candidate before issuance',
                  transport='native TLS, six stock SDKs, two private tenants',wire=str(path.relative_to(directory.parent)),
                  wire_sha256=sha(path),receipt=str(receipt.relative_to(directory.parent)),receipt_sha256=sha(receipt))
    return 'vector-file-batch-cancel',packets,codes,source
