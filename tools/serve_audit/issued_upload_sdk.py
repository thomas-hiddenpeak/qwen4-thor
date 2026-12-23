"""Bind multipart and file SDK successes to their owner, resource and downloaded release."""
from collections import Counter
import hashlib
import json
import re
from urllib.parse import parse_qsl

from .producer_sdk_evidence import require
from .render_sdk_matrix import sha

ROUTES = {
    'upload': ('POST', '/uploads'),
    'part': ('POST', '/uploads/{upload_id}/parts'),
    'complete': ('POST', '/uploads/{upload_id}/complete'),
    'cancel': ('POST', '/uploads/{upload_id}/cancel'),
    'list': ('GET', '/files'),
    'retrieve': ('GET', '/files/{file_id}'),
    'download': ('GET', '/files/{file_id}/content'),
    'delete': ('DELETE', '/files/{file_id}'),
}


def upload_rows(rows, business, clients, catalog):
    uploads, parts, files, cancelled, live = {}, [], {}, [], set()
    traces, packets = set(), []
    empty = hashlib.sha256(b'').hexdigest()
    counts = Counter()
    for receipt in rows:
        sdk, role, action = (receipt[k] for k in ('sdk', 'role', 'action'))
        row, data = receipt['wire'], receipt['data']
        verb, path = ROUTES[action]
        language, version = sdk.split('-', 1)
        require(sdk in clients and role in ('alpha', 'beta') and
                (row['lang'], row['version']) == ('js' if language == 'node' else 'python', version)
                and row['method'] == verb and catalog.match(row, client=sdk) == (verb, path),
                'SDK or upload route differs')
        require(re.fullmatch('req-[a-f0-9]{32}', row['trace']) and row['trace'] not in traces and
                all(re.fullmatch('[a-f0-9]{64}', row[k]) for k in ('request_sha256', 'reply_sha256'))
                and row['reply_sha256'] != empty, 'Missing or repeated exchange')
        query = sorted(parse_qsl(row['query'], strict_parsing=True))
        require(query == ([('limit', '50'), ('purpose', 'user_data')] if action == 'list' else []),
                'File list selector differs')
        traces.add(row['trace'])
        counts[action, row['status']] += 1
        packets.append((sdk, row))
        if action == 'upload':
            uid = data['id']
            require(row['status'] == 200 and data['status'] == 'pending' and data['object'] == 'upload'
                    and re.fullmatch('upload_[a-f0-9]{32}', uid) and uid not in uploads and
                    data['purpose'] == 'user_data' and data['bytes'] == business['source_bytes'],
                    'Invalid pending upload')
            uploads[uid] = dict(owner=role, status='pending', parts=[], name=data['filename'])
            continue
        if action == 'list':
            visible = {fid for fid in live if files[fid]['owner'] == role}
            require(row['status'] == 200 and len(data['ids']) == len(visible) == 1 and
                    set(data['ids']) == visible and data['has_more'] is False, 'Owner file list differs')
            continue
        ident = row['path'].split('/')[3]
        is_upload = action in ('part', 'complete', 'cancel')
        resource = (uploads if is_upload else files).get(ident)
        require(resource is not None and (is_upload or ident in live), 'Unknown upload or deleted file')
        if role != resource['owner']:
            require(action in ('cancel', 'retrieve') and row['status'] == 404 and
                    data == {'status': 404, 'error': 'object_not_found'}, 'Unexpected cross-client access')
            continue
        require(row['status'] == 200, 'Owner SDK did not succeed')
        if is_upload:
            require(resource['status'] == 'pending', 'Upload is no longer pending')
        if action == 'part':
            pid = data['id']
            require(data['object'] == 'upload.part' and data['upload_id'] == ident and
                    re.fullmatch('part_[a-f0-9]{32}', pid) and pid not in parts, 'Unbound upload part')
            parts.append(pid)
            resource['parts'].append(pid)
        elif action == 'complete':
            file = data['file']
            fid = file['id']
            require(len(resource['parts']) == 2 and data['id'] == ident and data['status'] == 'completed'
                    and file['filename'] == resource['name'] and file['purpose'] == 'user_data'
                    and file['bytes'] == business['source_bytes'] and re.fullmatch('file_[a-f0-9]{32}', fid)
                    and fid not in files, 'Published file differs from its upload')
            resource['status'] = 'completed'
            files[fid] = dict(owner=role, metadata=file, downloaded=False)
            live.add(fid)
        elif action == 'cancel':
            require(data['id'] == ident and data['status'] == 'cancelled' and
                    not resource['parts'], 'Cancellation did not retire a pending upload')
            resource['status'] = 'cancelled'
            cancelled.append(ident)
        elif action == 'retrieve':
            require(data == resource['metadata'], 'Unexpected file metadata')
        elif action == 'download':
            require(data == dict(bytes=business['source_bytes'], sha256=business['source_sha256'])
                    and row['reply_sha256'] == business['source_sha256'], 'Downloaded release bytes differ')
            resource['downloaded'] = True
        elif action == 'delete':
            require(data['id'] == ident and data['deleted'] is True and resource['downloaded'],
                    'Downloaded file was not retired')
            live.remove(ident)
    require(not live and all(u['status'] != 'pending' for u in uploads.values()) and
            (list(uploads), parts, list(files), cancelled) ==
            (business['uploads'], business['parts'], business['files'], business['cancelled']) and
            counts == {('upload',200):8, ('part',200):6, ('complete',200):3, ('cancel',200):5,
                       ('list',200):4, ('retrieve',200):4, ('retrieve',404):3, ('download',200):3,
                       ('delete',200):3, ('cancel',404):1}, 'Incomplete release handoff')
    return packets


def campaign(directory, clients, catalog):
    receipt, wire = directory/'issued.json', directory/'wire.json'
    proof = json.loads(receipt.read_bytes())
    source = directory.parent/'serve-live-outbound-sip-20261201/delivery.json'
    release = json.loads(source.read_bytes())['publication']
    business = json.loads((directory/'business.json').read_bytes())
    prior = directory.parent/'serve-realtime-call-controls-sdk-20261201/actors/issued_calls.py'
    require(proof['status'] == business['status'] == 'PASS' and
            proof['revision'] == release['publication_revision'] and proof['manifest'] == release['primary'] and
            proof['engine'] == release['engine'] and proof['source_sha256'] == business['source_sha256'] == sha(source)
            and business['source_bytes'] == source.stat().st_size and business['chat'] == '42'
            and proof['business_sha256'] == sha(directory/'business.json') and
            proof['wire_sha256'] == business['wire_sha256'] == sha(wire), 'Issued release or SDK evidence differs')
    require(set(proof['actors']) == {'stage.py','namespace.sh','upload_business.py','upload_business.mjs'}
            and all(sha(directory/'actors'/n) == h for n,h in proof['actors'].items())
            and proof['base_harness_sha256'] == sha(prior), 'Upload actors changed')
    require(proof['strict_lease'] == 'COMPLETED' and proof['monitor_samples'] > 0 and
            all(proof[k] is True for k in ('model_context_observed','worker_reaped','lease_held_through_cleanup',
                                           'ports_released','deployment_unchanged'))
            and proof['external_route'] is False and proof['remaining'] == [] and proof['model_exit'] == 0
            and proof['model_starts'] == proof['ingress_starts'] == proof['chats'] == 1
            and proof['sdk_requests'] == 40 and proof['protected_deployment_files'] == 20, 'Invalid model lifecycle')
    packets = upload_rows(json.loads(wire.read_bytes()), business, clients, catalog)
    statuses = dict(Counter(str(row['status']) for _,row in packets))
    origin = dict(revision=proof['revision'],manifest=proof['manifest'],requests=len(packets),
                  transport='Authenticated native HTTPS multipart upload and file download',
                  receipt=str(receipt.relative_to(directory.parent)),receipt_sha256=sha(receipt),wire_sha256=sha(wire))
    return 'issued-upload-handoff', packets, statuses, origin
