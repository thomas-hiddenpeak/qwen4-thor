"""Carry the same cancelled project-file batch across native service generations."""
from collections import Counter
import http.client
import json
from pathlib import Path
import re
import ssl
import time
from urllib.parse import urlsplit

from .producer_sdk_evidence import require
from .vector_batch_cancel_business import BatchClient, batch_state, fingerprint, settled, upload_sources
from .vector_file_business import reader

ROOT = Path(__file__).resolve().parents[2]
PUBLICATION = ROOT / 'docs/evidence/serve-hosted-skill-archives-20261130/delivery.json'
CONTRACT = ROOT / 'docs/SSD_OFFLOAD_CONTRACT.md'
SDK = 'node-7.47.0'
LIMIT = {'primary': 32, 'light': 14}
VARY = {'x-stainless-lang', 'x-stainless-package-version'}


def documents():
    publication = json.loads(PUBLICATION.read_bytes())['publication']
    return {f"q4t-release-{publication['publication_revision']}.txt":
            (json.dumps(publication, indent=2) + '\n').encode(),
            'ssd-offload-contract.txt': CONTRACT.read_bytes()}


def standard_get(endpoint, key, context, path):
    conn = http.client.HTTPSConnection(endpoint.hostname, endpoint.port,
                                       timeout=12, context=context)
    try:
        target = endpoint.path.rstrip('/') + path
        conn.request('GET', target, headers={'Authorization': 'Bearer ' + key})
        response = conn.getresponse()
        return dict(method='GET', path=target, role='owner', status=response.status,
                    trace=response.getheader('X-Request-Id'), vary=response.getheader('Vary'),
                    mime=response.getheader('Content-Type'), reply=json.loads(response.read()))
    finally:
        conn.close()


def scenario(role, send, standard, contents, previous=None, wait=time.sleep):
    require(role in LIMIT and (role == 'primary') == (previous is None), 'Wrong batch handoff phase')
    exchanges = []
    seen = set() if previous is None else {row['wire']['trace'] for row in previous['exchanges']}

    def record(packet):
        row = packet['wire']
        require(len(exchanges) < LIMIT[role] and re.fullmatch(r'req-[0-9a-f]{32}', row['trace'])
                and row['trace'] not in seen, 'Batch handoff request budget or identity changed')
        exchanges.append(packet)
        seen.add(row['trace'])
        return packet

    client = BatchClient(SDK, lambda command: record(send(command)))
    if previous is None:
        files = upload_sources(client, contents)
        store = client.call('store', 'create', 'POST', '/vector_stores',
                            params={'name': 'Cancelled release file indexing'})['id']
        parent = '/vector_stores/' + store + '/file_batches'
        created = client.call('batch', 'create', 'POST', parent, [store],
                              dict(file_ids=[value['id'] for value in files.values()]))
        batch = created['id']
        require(batch_state(created, store, batch, 2)['in_progress'] > 0, 'Batch never entered indexing')
    else:
        files, store, batch = (previous[name] for name in ('files', 'store', 'batch'))
        parent = '/vector_stores/' + store + '/file_batches'
    target = parent + '/' + batch
    params = {'vector_store_id': store}

    def public(terminal):
        row = record({'wire': standard(target)})['wire']
        require((row['method'], row['path'], row['role'], row['status']) == ('GET', '/v1'+target, 'owner', 200)
                and row['mime'].split(';')[0] == 'application/json'
                and VARY <= {v.strip().lower() for v in (row['vary'] or '').split(',')}
                and row['reply'] == dict(terminal, object='vector_store.file_batch'),
                'Default HTTP representation differs from the persisted SDK batch')

    peer = client.call('batch', 'cancel', 'POST', target+'/cancel', [batch], params, role='peer', status=404)
    require(peer['error']['code'] == 'object_not_found', 'Peer observed the project batch')
    receipt = client.call('batch', 'cancel', 'POST', target+'/cancel', [batch], params)
    initial = batch_state(receipt, store, batch, 2)
    if previous is None:
        require(initial['in_progress'] or initial['cancelled'], 'Owner cancelled a finished batch')
        terminal = settled(client, store, batch, 2, 'cancelled', wait)
        require(terminal['file_counts']['cancelled'] == 2, 'Both project sources must reach cancelled')
    else:
        terminal = previous['terminal']
        require(receipt == terminal and client.call('batch','retrieve','GET',target,[batch],params) == terminal,
                'Original terminal receipt changed after restart')
    public(terminal)
    page = client.call('batch','listFiles','GET',target+'/files',[batch],params)
    entries = page['data']
    require(page['has_more'] is False and len(entries) == len(files) and
            {v['id'] for v in entries} == {v['id'] for v in files.values()} and
            all(v['vector_store_id'] == store for v in entries) and
            Counter(v['status'] for v in entries) == {'cancelled': 2}, 'Cancelled batch membership changed')
    if previous is not None:
        result = client.call('store','delete','DELETE','/vector_stores/'+store,[store])
        require(result['deleted'] and result['id'] == store, 'Recovered store cleanup failed')
    for name, data in contents.items():
        file = files[name]['id']
        expected = fingerprint(data)
        require(files[name] == dict(id=file, **expected) and
                client.call('file','content','GET','/files/'+file+'/content',[file]) == expected,
                'Source document changed during handoff')
        if previous is not None:
            result = client.call('file','delete','DELETE','/files/'+file,[file])
            require(result['deleted'] and result['id'] == file, 'Original file cleanup failed')
    return dict(sdk=SDK, phase=role, store=store, batch=batch, files=files,
                terminal=terminal, exchanges=exchanges)


def verify(record, role, contents, previous=None):
    packets = iter(record['exchanges'])
    def next_packet():
        packet = next(packets, None)
        require(packet is not None, 'Incomplete batch handoff receipt')
        return packet
    actual = scenario(role, lambda _: next_packet(), lambda _: next_packet()['wire'],
                      contents, previous, wait=lambda _: None)
    require(actual == record and next(packets, None) is None, 'Batch handoff receipt differs from replay')


def execute(directory, role, runtime, base, owner, peer, certificate, previous=None):
    contents = documents()
    config = dict(base=base, owner=owner, peer=peer, certificate=str(certificate), family='vector-batch')
    endpoint, context = urlsplit(base), ssl.create_default_context(cafile=str(certificate))
    with (directory/'vector-batch-sdk.stderr').open('x') as log, reader(SDK, runtime, config, log) as send:
        result = scenario(role, send, lambda path: standard_get(endpoint, owner, context, path), contents, previous)
    verify(result, role, contents, previous)
    return result
