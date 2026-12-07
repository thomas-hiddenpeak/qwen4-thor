"""Restore a reviewed project thread and two historical headers into a fresh test store."""
from collections import Counter
import hashlib
import json
import os

from tools.serve_service.package import require, sha


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


def historical_inputs(source, accepted):
    """Check the released business trace and select its application records."""
    raw = json.loads((source / 'sdk.json').read_bytes())
    require(sha(source / 'sdk.json') == accepted['wire_sha256'] and
            raw['thread'] == accepted['thread'] and
            raw['item_ids'] == accepted['item_ids'] and len(raw['item_ids']) == 4 and
            raw['continuedAnswer'] == raw['initialAnswer'] == {'revision': raw['revision']},
            'different original project conversation')
    store = source / 'objects'
    inputs = {'.q4t-format': sha(store / '.q4t-format')}
    counts = Counter()
    header = None
    for file in sorted(store.glob('*.json')):
        parts = file.name.split('.')
        require(len(parts) == 4 and parts[-1] == 'json', 'unknown historical object filename')
        _, kind, identifier, _ = parts
        if kind == 'chatkit_session' or identifier == 'file_q4t_state_keys_v1':
            continue
        require(not file.is_symlink() and file.is_file() and file.stat().st_size <= 1024**2,
                'unexpected historical test file')
        wrapped = json.loads(file.read_bytes())
        row = wrapped['record']
        require(row['kind'] == kind and identifier == row['id'] and
                row['owner'] == parts[0] == hashlib.sha256(b'client:alpha').hexdigest() and
                hashlib.sha256(encoded(row)).hexdigest() == wrapped['sha256'],
                'historical record identity differs')
        if kind == 'chatkit_thread':
            require(identifier == raw['thread'] and
                    [item['id'] for item in row['data']['items']] == raw['item_ids'] and
                    row['data']['thread']['status'] == {'type': 'active'},
                    'stored history differs from original SDK items')
            header = row
        if kind == 'file':
            require(row['data'].get('format') == 'q4t.file.v1', 'unexpected internal file')
        if kind == 'tool_run':
            require(row['data'].get('format') == 'q4t.binary_chunk.v1',
                    'unexpected historical tool object')
        inputs[file.name] = sha(file)
        counts[kind] += 1
    require(counts == {'chatkit_thread': 1, 'agent': 1, 'response': 2, 'item': 4,
                       'file': 1, 'tool_run': 1} and header is not None,
            'historical thread graph changed')
    return dict(files=inputs, thread=header['id'], workflow=header['data']['workflow'],
                reader=header['data']['thread']['user'], items=raw['item_ids'],
                revision=raw['revision'], created_at=header['created_at'],
                owner=header['owner'], format=header['format'], archive_user='archive-auditor',
                newer='cthr_recent_archive_review', older='cthr_old_archive_review')


def restore(source, accepted, destination):
    """Build only a new directory. Preserve every released input and omit credentials."""
    fixture = historical_inputs(source, accepted)
    require(not destination.exists(), 'a new test store is required')
    destination.mkdir(mode=0o700)
    def write(name, body):
        with (destination / name).open('xb') as output:
            os.fchmod(output.fileno(), 0o600)
            output.write(body)
    for name, digest in fixture['files'].items():
        write(name, (source / 'objects' / name).read_bytes())
        require(sha(destination / name) == digest, 'historical test item changed during restore')
    for field, age, status in (('newer', 1, 'active'), ('older', 2, 'invalid')):
        identifier = fixture[field]
        created = fixture['created_at'] - age
        header = dict(id=identifier, object='chatkit.thread', created_at=created,
                      title=None, status=dict(type=status), user=fixture['archive_user'])
        stored = dict(format=fixture['format'], owner=fixture['owner'], kind='chatkit_thread',
                      id=identifier, revision=1, created_at=created, expires_at=0,
                      data=dict(thread=header, items=[], workflow=fixture['workflow'],
                                created_by='cksess_historical_archive', session_only=False))
        body = encoded(stored)
        wrap = dict(record=stored, sha256=hashlib.sha256(body).hexdigest())
        write('.'.join((fixture['owner'], 'chatkit_thread', identifier, 'json')), encoded(wrap))
    return fixture
