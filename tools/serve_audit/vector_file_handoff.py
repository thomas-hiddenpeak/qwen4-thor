"""Read the same ingested release file across two native service generations."""
import base64
import hashlib
import json
from pathlib import Path
import time

from tools.serve_audit.vector_file_business import reader
from tools.serve_service.package import require


SDK = 'node-7.47.0'
SOURCE = (Path(__file__).resolve().parents[2] / 'docs/evidence' /
          'serve-vault-create-metadata-20261130/delivery.json')
LIMIT = {'primary': 14, 'light': 10}
DOCUMENT_SHA256 = '0b9d663e64c91be4a655f0d9dd18c3d485120baf18250e6e8f2923377438ad63'


def digest(data):
    return dict(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))


def source_document(path=SOURCE):
    publication = json.loads(Path(path).read_bytes())['publication']
    data = (json.dumps(publication, indent=2) + '\n').encode()
    require(publication['publication_revision'] == 628 and len(data) == 493 and
            digest(data)['sha256'] == DOCUMENT_SHA256, 'Original release document changed')
    return data


def scenario(role, send, document, previous=None, pause=time.sleep):
    require(role in LIMIT and (role == 'primary') == (previous is None), 'Invalid vector file phase')
    revision = json.loads(document)['publication_revision']
    name = f'q4t-release-{revision}.txt'
    attributes = {'': '发行', 'revision': revision}
    match = dict(type='and', filters=[dict(type='and', filters=[]), dict(type='eq', key='', value='发行'),
                                      dict(type='in', key='revision', value=['x' * 513, revision])])
    wanted = digest(document)
    require(wanted['sha256'] == DOCUMENT_SHA256, 'Unexpected release document')
    records = []
    traces = set()
    if previous:
        traces.update(packet['wire']['trace'] for packet in previous['exchanges'])

    def call(resource, op, verb, path, args=(), params=None, tenant='owner', status=200):
        require(len(records) < LIMIT[role], 'Vector handoff request bound exceeded')
        fields = params or {}
        result = send(dict(role=tenant, resource=resource, op=op, args=list(args),
                           params=fields, expected=status))
        row, parsed = result['wire'], result['parsed']
        require((row['method'], row['path'], row['query'], row['status'], row['role']) ==
                (verb, '/v1' + path, '', status, tenant), 'Vector file endpoint, query, tenant or status changed')
        require(row['trace'] and row['trace'] not in traces, 'Missing or reused vector file request ID')
        traces.add(row['trace'])
        reply = row['reply']
        if 'document' in fields:
            require(row['request_type'] == 'multipart/form-data' and row['body'] is None,
                    'Release file was not uploaded as multipart')
        elif verb == 'POST':
            body = {k: v for k, v in fields.items() if k != 'vector_store_id'}
            require(row['body'] == body, 'Vector SDK submitted different fields')
        if status == 404:
            require(parsed is None and row['mime'] == 'application/json' and reply['error'].get('message'),
                    'Expected an SDK error for the inaccessible file')
        elif resource == 'file' and op == 'content':
            require(row['mime'] != 'application/json' and parsed == reply == wanted,
                    'Source file bytes changed after detaching')
        else:
            require(row['mime'] == 'application/json' and isinstance(parsed, dict)
                    and all(k in parsed and parsed[k] == v for k, v in reply.items()),
                    'SDK projection does not match the native response')
        records.append(result)
        pause(.22)
        return reply

    if role == 'primary':
        store = call('store', 'create', 'POST', '/vector_stores', params=dict(name=name))['id']
        file = call('file', 'create', 'POST', '/files', params=dict(purpose='assistants',
            document=dict(name=name, base64=base64.b64encode(document).decode())))
        require(file['filename'] == name and file['bytes'] == len(document), 'Uploaded different file')
        file_id = file['id']
    else:
        require(previous['role'] == 'primary' and previous['document'] == wanted, 'Missing original file receipt')
        store, file_id = previous['store'], previous['file_id']
    require(store.startswith('vs_') and file_id.startswith('file_'), 'Invalid vector store or source file ID')
    stores = '/vector_stores/' + store
    files = stores + '/files'
    member = files + '/' + file_id
    root_file = '/files/' + file_id
    parent = dict(vector_store_id=store)

    def same_file(value):
        require(value['id'] == file_id and value['vector_store_id'] == store and value['attributes'] == attributes,
                'Persisted file identity or attributes differ')

    def search(filters, hit):
        found = call('store', 'search', 'POST', stores + '/search', [store],
                     dict(query='Which revision was published?', max_num_results=1, filters=filters))['data']
        require([x['file_id'] for x in found] == ([file_id] if hit else []), 'Filtered retrieval selected another file')
        if hit:
            result, = found
            require(result['filename'] == name and result['attributes'] == attributes and
                    len(result['content']) == 1 and json.loads(result['content'][0]['text']) == json.loads(document),
                    'Retrieved release document or attributes changed')

    if role == 'primary':
        same_file(call('member', 'create', 'POST', files, [store], dict(file_id=file_id, attributes=attributes)))
        for _ in range(10):
            value = call('member', 'retrieve', 'GET', member, [file_id], parent)
            same_file(value)
            if value['status'] == 'completed':
                break
            require(value['status'] == 'in_progress', 'Original release file ingestion failed')
            pause(.35)
        else:
            raise TimeoutError('Original release file remained in progress')
        search(match, True)
    else:
        value = call('member', 'retrieve', 'GET', member, [file_id], parent)
        same_file(value)
        require(value['status'] == 'completed', 'Reopened vector file lost its terminal ingestion state')
        call('member', 'retrieve', 'GET', member, [file_id], parent, tenant='peer', status=404)
        chunks = call('member', 'content', 'GET', member + '/content', [file_id], parent)['data']
        require(len(chunks) == 1 and json.loads(chunks[0]['text']) == json.loads(document),
                'Reopened original chunk changed')
        search(dict(type='or', filters=[]), False)
        search(match, True)
        deletion = call('member', 'delete', 'DELETE', member, [file_id], parent)
        require(deletion == dict(id=file_id, object='vector_store.file.deleted', deleted=True),
                'Detach acknowledgement names another file')
        call('member', 'retrieve', 'GET', member, [file_id], parent, status=404)
        call('file', 'content', 'GET', root_file + '/content', [file_id])
        require(call('file', 'delete', 'DELETE', root_file, [file_id])['deleted'], 'Source file cleanup failed')
        require(call('store', 'delete', 'DELETE', stores, [store])['deleted'], 'Store cleanup failed')
    return dict(role=role, sdk=SDK, store=store, file_id=file_id, document=wanted, exchanges=records)


def check(record, role, document, previous=None):
    packets = iter(record['exchanges'])
    rebuilt = scenario(role, lambda command: next(packets), document, previous, lambda seconds: None)
    require(next(packets, None) is None and record == rebuilt, 'Unexpected vector file handoff receipt')
    return rebuilt


def execute(out, role, sdk_root, base, owner, peer, certificate, document, previous=None):
    config = dict(base=base, owner=owner, peer=peer, certificate=str(certificate))
    with (out/'vector-file-handoff.stderr').open('x') as errors:
        with reader(SDK, sdk_root, config, errors) as send:
            record = scenario(role, send, document, previous)
    return check(record, role, document, previous)
