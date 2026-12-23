"""Verify stored Chat pagination after an issued fallback and annotate its SDK cells."""
import base64
import csv
import gzip
import io
import json
import re
from urllib.parse import parse_qs

from tools.serve_audit.stored_audio_recovery import CLIENTS, digest, require


PARENT = 'serve-mediawiki-fulltext-20261205'
DIRECTORY = 'serve-chat-media-source-errors-20261207'
LIST = '/chat/completions/{completion_id}/messages'
CAMPAIGN = 'stored-messages-gateway-rollback'


def read(path):
    return json.loads(path.read_bytes())


def verify(directory, previous, record):
    prior = read(directory / 'business.json')
    issued = read(previous / 'issued.json')['publication']
    programs = read(previous / 'managed-versions.json')['programs']
    device = record['device']
    require(device['primary_manifest'] == issued['primary'] and
            device['fallback_manifest'] == issued['fallback'] and
            device['primary_engine'] == programs['primary'] == issued['engine'] and
            device['fallback_engine'] == programs['fallback'] != device['primary_engine'] and
            device['physical_revision'] == issued['publication_revision'], 'wrong issued packages')
    require(device['fault'] == {'role': 'gateway', 'signal': 'SIGABRT'} and
            device['model_starts'] == 2 and device['generations'] == [1, 2] and
            device['same_guardian'] and device['automatic_fallback_consumed'] and
            device['model_reaped'] and device['monitor_reaped'] and device['ports_released'] and
            device['lease_status'] == 'COMPLETED' and device['samples'] > 0 and
            device['protected_files'] == prior['device_receipt']['protected'], 'incomplete recovery')
    archive = (directory / 'wire.json.gz').read_bytes()
    require(digest(archive) == prior['archive_sha256'], 'source media archive changed')
    wire = json.loads(gzip.decompress(archive))
    source = prior['roles']['registered']
    source_id = source['created']['id']
    parent_capture, = (row for row in prior['roles']['primary']['captures']
                       if row['capture'] == '0-python-3.55.1')
    expected = [r['wire_sha256'] for r in parent_capture['requests']]
    bodies = [wire[h].encode() for h in expected]
    require(all(digest(body) == h for h, body in zip(expected, bodies, strict=True)),
            'source pages changed')
    first, last, denied = map(json.loads, bodies)
    messages = first['data'] + last['data']
    ids = [m['id'] for m in messages]
    require(record['stored_completion_id'] == source_id and
            first['has_more'] is True and last['has_more'] is False and
            ids == parent_capture['ids'] and len(set(ids)) == 3 and
            (first['first_id'], first['last_id'], last['first_id'], last['last_id']) ==
            (ids[0], ids[1], ids[2], ids[2]) and
            denied['error']['code'] == 'object_not_found', 'stored cursor identity')
    pdf = messages[0]['content_parts'][0]['file']['file_data']
    sound, text = messages[2]['content_parts']
    require([m['role'] for m in messages] == ['user', 'assistant', 'user'] and
            sound['type'] == 'input_audio' and text['type'] == 'text' and
            digest(base64.b64decode(pdf, validate=True)) == prior['generated_pdf']['pdf_sha256'] and
            digest(base64.b64decode(sound['input_audio']['data'], validate=True)) == prior['wave_sha256'],
            'stored multimodal input differs')
    seen = set()

    def trace(call, sdk):
        require(re.fullmatch(r'req-[a-f0-9]{32}', call['id']) and call['id'] not in seen and
                call['version'] == sdk.split('-', 1)[1], 'SDK or request identity')
        seen.add(call['id'])

    def reader(row, sdk):
        require(row['sdk'] == sdk and row['chat_id'] == source_id and row['ids'] == ids and
                row['roles'] == parent_capture['roles'] and row['kinds'] == parent_capture['kinds'] and
                row['parsed_parts_equal_wire'] and row['denial'] == 'object_not_found',
                'client lost a role, source, or tenant denial')
        calls = row['requests']
        require([r['wire_sha256'] for r in calls] == expected and
                [(r['role'], r['status']) for r in calls] ==
                [('owner', 200), ('owner', 200), ('peer', 404)], 'page bytes or tenant')
        require([parse_qs(r['query'], strict_parsing=True) for r in calls] ==
                [{'order': ['asc'], 'limit': ['2']},
                 {'order': ['asc'], 'limit': ['2'], 'after': [ids[1]]}, {}], 'wrong cursor')
        for call in calls:
            trace(call, sdk)
            require(call['method'] == 'GET' and call['path'] == '/v1/chat/completions/' + source_id +
                    '/messages' and call['request_sha256'] == digest(b''), 'wrong read operation')

    reader(record['before_fault'], 'python-3.55.1')
    require(set(record['after_fault']) == CLIENTS, 'missing successor client')
    for sdk, row in record['after_fault'].items():
        reader(row, sdk)
    follow = record['continuation']
    trace(follow['request'], 'python-3.55.1')
    original, = (r for r in source['captures'] if r['capture'] == 'write')
    call = follow['request']
    require(call['status'] == 200 and call['role'] == 'owner' and call['method'] == 'POST' and
            call['path'] == '/v1/chat/completions' and call['query'] == '' and
            call['request_sha256'] == original['requests'][0]['request_sha256'] and
            digest(follow['raw_reply'].encode()) == call['wire_sha256'], 'invalid continuation wire')
    reply = json.loads(follow['raw_reply'])
    choice = reply['choices'][0]
    require(reply['id'] != source_id and choice['finish_reason'] == 'stop' and
            json.loads(choice['message']['content']) == prior['expected_answer'] and
            reply['usage']['q4t_audio_preparation']['audio_tokens'] > 0 and
            len(seen) == device['sdk_requests'] == 22, 'continuation did not recover the content')


def annotate(directory, previous, original):
    record = read(directory / 'media-recovery.json')
    require(digest(original.encode()) == record['parent_matrix_sha256'] and
            (previous / 'matrix.csv').read_bytes() == original.encode(), 'wrong matrix parent')
    verify(directory, previous, record)
    rows = csv.DictReader(io.StringIO(original))
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=rows.fieldnames, lineterminator='\n')
    writer.writeheader()
    touched = set()
    pairs = 0
    for row in rows:
        key = row['method'], row['path'], row['sdk']
        if key[:2] == ('GET', LIST) and key[2] in CLIENTS:
            addition = [f'{CAMPAIGN}/200=2', f'{CAMPAIGN}/404=1']
        elif key == ('POST', '/chat/completions', 'python-3.55.1'):
            addition = [f'{CAMPAIGN}/200=1']
        else:
            addition = []
        if addition:
            require(key not in touched and CAMPAIGN not in row['post_recovery_http'],
                    'duplicate recovery observation')
            touched.add(key)
            row['post_recovery_http'] = ' '.join(row['post_recovery_http'].split() + addition)
        pairs += bool(row['post_recovery_http'])
        writer.writerow(row)
    require(len(touched) == len(CLIENTS) + 1, 'missing SDK method')
    table = output.getvalue()
    return table, dict(post_recovery_http_pairs=pairs, recovered_message_readers=len(CLIENTS),
                       matrix_sha256=digest(table.encode()))
