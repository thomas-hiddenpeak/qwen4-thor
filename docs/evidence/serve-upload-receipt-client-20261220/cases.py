"""Native observations and mutations of the HTTP reply before SDK projection."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CAP = dict(uploads=dict(profile='q4t-uploads-v1', endpoint='/v1/uploads', create=True,
           creation_receipt=dict(header='Idempotency-Key', lookup_query='q4t_replay_only=true',
                                 retention_seconds=86400, operations=['create', 'parts'],
                                 replay='current_upload_or_pending_part',
                                 missing_receipt='stored_write_outcome_unknown')))


def fixtures():
    history = json.load(gzip.open(ROOT/'serve-upload-cancel-lookup-20261219/observation.json.gz'))['result']
    media = json.loads((ROOT/'serve-upload-media-parameters-20261212/thor.json').read_bytes())
    rows = []

    def add(name, spec, value, result='reject', *, code=200, headers=None, raw=None, known=True,
            old=False, caps=CAP):
        rows.append(dict(name=name, spec=spec, raw=raw if raw is not None else json.dumps(value),
                         result=result, code=code, headers=headers or {}, old=old, caps=caps,
                         target=value['id'] if known else None))

    original = history['spec']
    for tag, client in history['first']['clients'].items():
        pending = client['events'][0]['result']
        cancelled = client['events'][-1]['result']
        assert pending['id'] == cancelled['id'] == client['id']
        add(tag+'-created', original, pending, 'pending', known=False)
        add(tag+'-cancelled', original, cancelled, 'cancelled', old=True)
    add('expired', original, dict(pending, status='expired'), 'expired')
    add('still-pending', original, pending, 'pending')
    add('no-support', original, pending, 'blocked', caps={})
    add('no-create', original, pending, 'blocked',
        caps=dict(uploads=dict(CAP['uploads'], create=False)))
    add('no-body-override', dict(original, q4t_replay_only=False), pending, 'blocked')
    add('invalid-expiry', dict(original, expires_after=dict(anchor='created_at', seconds=3599)), pending, 'blocked')
    add('wrong-target', original, cancelled, raw=json.dumps(dict(cancelled, id='upload_'+'9'*32)))
    add('missing-created-id', original, dict(pending, id='upload_short'), known=False)
    for field, wrong in [('bytes', 4), ('filename', 'other'), ('purpose', 'batch'), ('object', 'file'),
                         ('expires_at', cancelled['created_at']+1), ('created_at', 0), ('file', None)]:
        add('cancel-'+field, original, dict(cancelled, **{field:wrong}), old=True)
    raw = json.dumps(cancelled)
    add('duplicate-status', original, cancelled, raw=r'{"st\u0061tus":"pending",'+raw[1:], old=True)
    add('bad-number', original, cancelled, raw=raw.replace('"bytes": 3', '"bytes": 3.00000000000000001'), old=True)
    for status in ('pending', 'expired', 'cancelled', 'unknown'):
        add('unexpected-file-'+status, original, dict(pending, status=status, file={}))
    add('invalid-state', original, dict(pending, status='canceled'))
    for code in (202, 206, 307, 308, 401, 409, 429, 500, 503):
        headers = {'location':'/v1/uploads'} if code in (307, 308) else {}
        add('code-'+str(code), original, cancelled, str(code) if code >= 300 else 'reject',
            code=code, headers=headers, old=code < 300)
    add('lost', original, pending, 'lost', code=0)
    for key, value in [('content-range','bytes 0-1/3'), ('content-type','text/plain'),
                       ('content-length','1'), ('content-encoding','unknown')]:
        add(key, original, cancelled, headers={key:value})
    add('truncated-json', original, cancelled, raw=raw[:-1])

    completed = next(r['data'] for r in media['requests'] if r.get('data', {}).get('status') == 'completed')
    spec = dict(bytes=media['bytes'], filename='issued.json', mime_type=media['declared_mime'], purpose='assistants')
    add('original-file', spec, completed, 'completed')
    add('completed-without-id', spec, completed, 'completed', known=False)
    add('missing-file', spec, {k:v for k,v in completed.items() if k != 'file'})
    add('null-file', spec, dict(completed, file=None))
    file = completed['file']
    for key, value in [('id', completed['id']), ('filename', 'different.json'), ('object', 'upload'),
                       ('bytes', True), ('bytes', 999), ('purpose', 'vision'), ('created_at', completed['created_at']-1),
                       ('status', 'error'), ('expires_at', None), ('expires_at', file['created_at']+3600)]:
        add('file-'+key+'-'+str(value), spec, dict(completed, file=dict(file, **{key:value})))
    raw = json.dumps(completed)
    add('duplicate-file-id', spec, completed, raw=raw.replace('"file": {', r'"file": {"\u0069d":"other",'))
    add('rounded-file-bytes', spec, completed, raw=raw.replace(
        json.dumps(file), json.dumps(file).replace('"bytes": 9103', '"bytes": 9103.00000000000001')))
    add('exact-count', spec, completed, 'completed', raw=raw.replace(' 9103,', ' 91030e-1,'))
    for purpose, ttl in [('batch', None), ('batch', 3600), ('user_data', 2592000)]:
        name = purpose + '-' + str(ttl)
        request = dict(spec, purpose=purpose, filename='资料.jsonl')
        if ttl is not None:
            request['expires_after'] = dict(anchor='created_at', seconds=ttl)
        row = deepcopy(completed)
        for part in (row, row['file']):
            part.update(purpose=purpose, filename=request['filename'])
        add('missing-ttl-'+name, request, row)
        wrong = dict(row['file'], expires_at=row['created_at']+(ttl or 2592000))
        add('wrong-clock-'+name, request, dict(row, file=wrong))
        correct = dict(row['file'], expires_at=file['created_at']+(ttl or 2592000))
        add('ttl-'+name, request, dict(row, file=correct), 'completed')
        if ttl == 3600:
            for seconds, verdict in ((3.6e3, 'completed'), (3600.1, 'blocked')):
                spec_ttl = dict(request, expires_after=dict(anchor='created_at', seconds=seconds))
                add('seconds-'+str(seconds), spec_ttl, dict(row, file=correct), verdict)
    add('bytes-integral', dict(original, bytes=3.0), pending, 'pending')
    add('bytes-fractional', dict(original, bytes=3.5), pending, 'blocked')
    assert len({r['name'] for r in rows}) == len(rows)
    return rows
