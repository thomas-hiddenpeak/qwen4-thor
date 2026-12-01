"""Verify the file exchanges, actual model answers and each attributable Batch SDK result."""
from collections import Counter
import hashlib
import json

from .batch_project_records import FILE, ROLES, TRACE, scenario, source_file, verify_output
from .producer_sdk_evidence import require
from .render_sdk_matrix import sha


def verify(sdk_rows, controls, business, publication, clients, catalog):
    files = business['files']
    expected_inputs = {}
    for role in ROLES:
        for kind in ('query','withdrawal'):
            raw = source_file(publication, role, kind)
            expected_inputs[files[role][kind]] = dict(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
    require(expected_inputs == business['input_bytes'], 'Batch JSONL did not use the issued project record')
    data = iter(sdk_rows)
    packets = []
    def replay(client, _command):
        packet = next(data,None)
        require(packet is not None and packet['sdk'] == client, 'Missing or misattributed Batch reader')
        packets.append((client,packet['wire']))
        return packet
    handoff = scenario(clients, publication, files, replay, catalog, lambda:None)
    require(next(data,None) is None and handoff == business['handoff'] and
            34 <= len(packets) == handoff['sdk_requests'] <= 65, 'Incorrect number of Batch calls')

    expected_controls = [('POST','/v1/files',role) for role in ROLES for _ in range(2)]
    known = {f:role for role,values in files.items() for f in values.values()}
    for job in handoff['jobs']:
        terminal = handoff['terminal'][job['id']]
        role = job['role']
        for key in ('output_file_id','error_file_id'):
            ident = terminal.get(key)
            if ident:
                require(FILE.fullmatch(ident) and ident not in known, 'Result file reused by another Batch')
                known[ident] = role
        if job['kind'] == 'query':
            output = business['outputs'][role]
            require(output['file'] == terminal['output_file_id'], 'Downloaded another Batch result file')
            expected_controls.append(('GET','/v1/files/'+output['file']+'/content',role))
            raw = output['text'].encode()
            require(output['sha256'] == hashlib.sha256(raw).hexdigest(), 'Batch download digest differs')
            verify_output(raw, role, publication)
    require(business['retired'] == list(known) and set(business['outputs']) == set(ROLES),
            'File cleanup missed an input or result')
    expected_controls += [('DELETE','/v1/files/'+f,role) for f,role in known.items()]
    require(expected_controls == [(r['method'],r['path'],r['role']) for r in controls] and all(
            r['status'] == 200 and TRACE.fullmatch(r['trace']) for r in controls), 'Unaccounted file requests')
    for row in controls:
        if row['method'] == 'GET':
            output = business['outputs'][row['role']]
            require(row['sha256'] == output['sha256'] and row['bytes'] == len(output['text'].encode()),
                    'Downloaded bytes differ from the model row')
    traces = [row['trace'] for _,row in packets]+[r['trace'] for r in controls]
    require(len(traces)==len(set(traces)) and sum(r['status']==404 for _,r in packets)==6,
            'Duplicate or missing tenant denial')
    return packets


def campaign(directory, clients, catalog):
    release_dir = directory.parent/'serve-live-media-discovery-20261201'
    release = release_dir/'delivery.json'
    packages = release_dir/'packages.json'
    delivery = json.loads(release.read_bytes())
    pub = delivery['publication']
    receipt = directory/'issued.json'
    proof = json.loads(receipt.read_bytes())
    business = json.loads((directory/'business.json').read_bytes())
    require(pub['status'] == proof['status'] == business['status'] == 'PASS' and pub['desired']=='STOPPED' and
            (proof['revision'],proof['manifest'],proof['engine']) ==
            (pub['publication_revision'],pub['primary'],pub['engine']) and
            proof['ingress'] == json.loads(packages.read_bytes())['packages']['primary']['native_gateway'] and
            delivery['evidence_sha256']['packages.json'] == sha(packages) and
            proof['source_sha256'] == business['source_sha256'] == sha(release) and
            business['publication'] == proof['revision'] and business['chat']=='42',
            'Batch source, published package or independent Chat differs')
    require(proof['business_sha256']==sha(directory/'business.json') and
            proof['wire_sha256']==business['wire_sha256']==sha(directory/'wire.json') and
            proof['file_wire_sha256']==business['file_wire_sha256']==sha(directory/'file-wire.json'),
            'Batch evidence content differs')
    names = {'stage.py','namespace.sh','batch_project_records.py','agent_registry_reader.py',
             'agent_registry_reader.mjs','agent_registry_business.py','batch_cancel_receipt.py'}
    require(set(proof['actors']) == names and
            all(sha(directory/'actors'/n)==h for n,h in proof['actors'].items()) and
            proof['base_harness_sha256']==sha(directory.parent/'serve-realtime-call-controls-sdk-20261201/actors/issued_calls.py'),
            'Batch actors or issued TLS harness differ')
    require(proof['strict_lease']=='COMPLETED' and proof['model_starts']==proof['ingress_starts']==proof['chats']==1
            and proof['monitor_samples']>0 and proof['protected_deployment_files']==20 and proof['model_exit']==0
            and proof['external_route'] is False and proof['remaining']==[] and
            all(proof[k] is True for k in ('model_context_observed','worker_reaped','lease_held_through_cleanup',
                                           'ports_released','deployment_unchanged')), 'Batch run or clean exit incomplete')
    controls = json.loads((directory/'file-wire.json').read_bytes())
    packets = verify(json.loads((directory/'wire.json').read_bytes()),controls,business,pub,clients,catalog)
    require(proof['sdk_requests']==len(packets) and proof['file_requests']==len(controls), 'Batch run totals differ')
    statuses = dict(Counter(str(w['status']) for _,w in packets))
    source = dict(revision=proof['revision'], manifest=proof['manifest'], requests=len(packets),
                  transport='Six stock Batch resources over authenticated native TLS with two scoped project outputs',
                  receipt=str(receipt.relative_to(directory.parent)),receipt_sha256=sha(receipt),wire_sha256=proof['wire_sha256'])
    return 'issued-project-batches',packets,statuses,source
