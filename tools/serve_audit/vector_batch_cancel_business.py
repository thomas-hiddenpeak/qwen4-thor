"""Exercise active vector batch cancellation, retained files and a subsequent project search."""
import base64
from collections import Counter
import hashlib
import json
import re
import time
from urllib.parse import parse_qsl

from .producer_sdk_evidence import require


FILE_CONTENT = '/files/{file_id}/content'
BATCH = '/vector_stores/{vector_store_id}/file_batches/{batch_id}'
CANCEL = BATCH + '/cancel'
PUBLICATION_QUERY = 'What publication revision was registered for this release?'


def fingerprint(data):
    return dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())


class BatchClient:
    """Issue or replay one SDK exchange and check that it addressed the intended operation."""

    def __init__(self, sdk, send):
        self.sdk = sdk
        self.send = send

    def call(self, resource, operation, method, path, args=(), params=None, *, role='owner', status=200):
        params = params or {}
        command = dict(resource=resource, op=operation, args=list(args), params=params, role=role, expected=status)
        packet = self.send(command)
        row, parsed = packet['wire'], packet['parsed']
        require((row['method'], row['path'], row['role'], row['status']) == (method, '/v1'+path, role, status)
                and re.fullmatch(r'req-[0-9a-f]{32}', row['trace']), 'Unexpected vector SDK exchange')
        submitted = {k:v for k,v in params.items() if k != 'vector_store_id'}
        query = sorted(parse_qsl(row['query'], strict_parsing=True, keep_blank_values=True))
        expected_query = sorted((k,str(v)) for k,v in submitted.items()) if method == 'GET' else []
        require(query == expected_query, 'Unexpected vector request query')
        if path.endswith('/cancel'):
            require(method == 'POST' and row['request_bytes'] == 0 and row['body'] is None,
                    'The SDK sent a body on the cancellation request')
        elif 'document' in submitted:
            require(row['request_type'] == 'multipart/form-data' and row['body'] is None,
                    'File upload did not use multipart')
        else:
            require(row['body'] == (submitted if method == 'POST' else None), 'Vector request payload differs')
        reply = row['reply']
        if resource == 'batch' and operation not in ('list_files', 'listFiles'):
            language, version = self.sdk.split('-', 1)
            require((row['sdk_language'], row['sdk_version']) ==
                    ('js' if language == 'node' else language, version),
                    'Wrong vector batch SDK identity')
            if status == 200:
                vary = {h.strip().lower() for h in (row['vary'] or '').split(',')}
                require({'x-stainless-lang','x-stainless-package-version'} <= vary,
                        'Cache cannot distinguish vector batch presentations')
        if status >= 400:
            require(row['mime'] == 'application/json' and parsed is None and reply['error']['message'],
                    'SDK did not receive the expected error')
        else:
            require(all(key in parsed and parsed[key] == val for key,val in reply.items()),
                    'SDK response differs from the server reply')
            mime = 'application/octet-stream' if resource == 'file' and operation == 'content' else 'application/json'
            require(row['mime'] == mime, 'Wrong vector reply media type')
        return reply


def upload_sources(client, documents):
    sources = {}
    for name, content in documents.items():
        form = dict(name=name, base64=base64.b64encode(content).decode())
        reply = client.call('file', 'create', 'POST', '/files', params=dict(document=form, purpose='assistants'))
        require(reply['filename'] == name and reply['bytes'] == len(content) and reply['purpose'] == 'assistants',
                'Uploaded project document differs')
        sources[name] = dict(id=reply['id'], **fingerprint(content))
    require(len(sources) == len({item['id'] for item in sources.values()}) == 2, 'Missing project inputs')
    return sources


def batch_state(value, store, batch, total, *, object_type='vector_store.files_batch'):
    counts = value['file_counts']
    states = ('in_progress','cancelled','completed','failed')
    require((value['id'],value['vector_store_id'],value['object']) == (batch,store,object_type) and
            set(counts) == set(states) | {'total'} and all(type(n) is int and n >= 0 for n in counts.values()) and
            sum(counts[s] for s in states) == counts['total'] == total and counts['failed'] == 0,
            'Inconsistent batch identity or file counts')
    if counts['in_progress']:
        require(value['status'] == 'in_progress', 'Exposed terminal cancellation before the files drained')
    return counts


def settled(client, store, batch, total, target, wait):
    path = f'/vector_stores/{store}/file_batches/{batch}'
    for _ in range(20):
        record = client.call('batch','retrieve','GET',path,[batch],dict(vector_store_id=store))
        counts = batch_state(record,store,batch,total)
        if record['status'] == target:
            require(counts['in_progress'] == 0 and counts[target] > 0, 'Terminal batch still has work')
            return record
        require(record['status'] == 'in_progress' and counts['in_progress'] > 0, 'Unexpected batch outcome')
        wait(0.4)
    raise TimeoutError('Vector batch did not drain')


def cancel_scenario(client, sources, control_store, *, wait=time.sleep):
    store = client.call('store','create','POST','/vector_stores',params=dict(name='Project documents '+client.sdk))['id']
    require(store != control_store, 'Cancellation and control stores overlap')
    route = '/vector_stores/'+store
    files = [item['id'] for item in sources.values()]
    pending = client.call('batch','create','POST',route+'/file_batches',[store],dict(file_ids=files))
    batch = pending['id']
    require(batch_state(pending,store,batch,len(files))['in_progress'] == len(files) and
            pending['status'] == 'in_progress', 'Batch was not created with active files')
    parent = dict(vector_store_id=store)
    endpoint = route+'/file_batches/'+batch
    receipt = client.call('batch','cancel','POST',endpoint+'/cancel',[batch],parent)
    batch_state(receipt,store,batch,len(files))
    require(receipt['status'] in ('in_progress','cancelled'), 'Owner did not cancel active work')
    foreign = client.call('batch','cancel','POST',endpoint+'/cancel',[batch],parent,role='peer',status=404)
    sibling = client.call('batch','cancel','POST',f'/vector_stores/{control_store}/file_batches/{batch}/cancel',
                          [batch],dict(vector_store_id=control_store),status=404)
    require(foreign['error']['code'] == 'object_not_found' and sibling['error']['code'] == 'vector_batch_not_found',
            'Foreign tenant or unrelated store addressed the batch')
    terminal = settled(client,store,batch,len(files),'cancelled',wait)
    repeat = client.call('batch','cancel','POST',endpoint+'/cancel',[batch],parent)
    require(repeat == terminal, 'Repeated cancellation changed a settled batch')
    op = 'list_files' if client.sdk.startswith('python-') else 'listFiles'
    page = client.call('batch',op,'GET',endpoint+'/files',[batch],dict(parent,limit=10,order='asc'))
    entries = page['data']
    require(page['has_more'] is False and len(entries) == len(files) and {v['id'] for v in entries} == set(files)
            and all(v['vector_store_id'] == store for v in entries), 'Settled batch membership differs')
    counts = Counter(v['status'] for v in entries)
    require(counts == Counter({s:terminal['file_counts'][s] for s in ('completed','cancelled') if terminal['file_counts'][s]})
            and counts['cancelled'] > 0, 'Batch cancellation did not cancel a member')
    removed = client.call('store','delete','DELETE',route,[store])
    require(removed['id'] == store and removed['deleted'] is True, 'Store deletion failed')
    for item in sources.values():
        ident = item['id']
        actual = client.call('file','content','GET','/files/'+ident+'/content',[ident])
        require(actual == {k:item[k] for k in ('sha256','bytes')}, 'Source changed during batch cancellation')
    return dict(store=store,batch=batch,counts=terminal['file_counts'])


def control_search(client, store, sources, release_name, revision, *, generate, standard_create, wait=time.sleep):
    ident = sources[release_name]['id']
    route = '/vector_stores/'+store
    created = standard_create(route+'/file_batches',dict(file_ids=[ident]))
    batch = created['id']
    require(batch_state(created,store,batch,1,object_type='vector_store.file_batch')['in_progress'] == 1,
            'Standard HTTP control batch did not start')
    target = route+'/file_batches/'+batch
    foreign = client.call('batch','cancel','POST',target+'/cancel',[batch],dict(vector_store_id=store),role='peer',status=404)
    require(foreign['error']['code'] == 'object_not_found', 'Foreign client cancelled independent ingestion')
    terminal = settled(client,store,batch,1,'completed',wait)
    require(terminal['file_counts']['completed'] == 1 and terminal['file_counts']['cancelled'] == 0,
            'Following batch did not finish indexing')
    unchanged = client.call('batch','cancel','POST',target+'/cancel',[batch],dict(vector_store_id=store))
    require(unchanged == terminal, 'Late cancellation changed a completed batch')
    def check_hit(hits):
        require(len(hits) == 1 and hits[0]['file_id'] == ident and hits[0]['filename'] == release_name,
                'Independent retrieval selected the wrong release')
    found = client.call('store','search','POST',route+'/search',[store],dict(query=PUBLICATION_QUERY,max_num_results=1))
    check_hit(found['data'])
    text = found['data'][0]['content'][0]['text']
    require(json.loads(text)['publication_revision'] == revision, 'Search result lost the publication revision')
    answer = None
    if generate:
        result = client.call('response','create','POST','/responses',params=dict(
            model='qwen3.8-flash-next', temperature=0, reasoning={'effort':'none'}, max_output_tokens=256,
            max_tool_calls=1, parallel_tool_calls=False, tools=[dict(type='file_search',vector_store_ids=[store],max_num_results=1)],
            tool_choice={'type':'file_search'}, include=['file_search_call.results'],
            instructions='Search the release document once. Answer with the integer value of publication_revision.',
            input=PUBLICATION_QUERY))
        tools = [v for v in result['output'] if v['type'] == 'file_search_call']
        require(result['status'] == 'completed' and len(tools) == 1 and tools[0]['status'] == 'completed',
                'Native file search did not complete')
        check_hit(tools[0]['results'])
        answer = ' '.join(p['text'] for v in result['output'] if v['type'] == 'message'
                          for p in v['content'] if p['type'] == 'output_text')
        require(set(re.findall(r'(?<![\w])\d+(?![\w])',answer)) == {str(revision)}, 'Incorrect release answer')
    require(client.call('store','delete','DELETE',route,[store])['deleted'], 'Control store deletion failed')
    for value in sources.values():
        fid = value['id']
        deleted = client.call('file','delete','DELETE','/files/'+fid,[fid])
        require(deleted['id'] == fid and deleted['deleted'] is True, 'File cleanup failed')
    return dict(batch=batch,store=store,file=ident,answer=answer)
