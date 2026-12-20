"""Replay Upload and ChatKit reply projections. Do not load any session secret."""
import json
from pathlib import Path
import runpy

ROOT = Path(__file__).resolve().parent.parent
STATES = ('completed', 'cancelled', 'expired')


def cases():
    rows = []
    uploads = {r['name']:r for r in runpy.run_path(str(
        ROOT/'serve-upload-receipt-client-20261220/cases.py'))['fixtures']()}
    media = json.loads((ROOT/'serve-upload-media-parameters-20261212/thor.json').read_bytes())
    parts = [r['data']['id'] for r in media['requests'][:4] if r['action']=='part']
    assert len(parts)==2 and parts[0]!=parts[1]
    source = json.loads((ROOT/'serve-chatkit-session-status-20261220/thor.json').read_bytes())['business']
    session = next(r['projection'] for r in source['requests'] if r['name']=='sdk-status')
    assert session['status']=='cancelled' and set(session)=={'id','expires_at','object','status'}

    for action in ('complete','cancel','chatkit'):
        chat = action=='chatkit'
        complete = action=='complete'
        if chat:
            original = dict(session, object='chatkit.session', client_secret='redacted-fixture', user='fixture')
            args = dict(id=session['id'], expires=session['expires_at'])
        else:
            item = uploads['original-file' if complete else 'python-2.8.1-cancelled']
            original = json.loads(item['raw'])
            args = dict(request=item['spec'], id=original['id'])
            if complete:
                args['body'] = dict(part_ids=parts)
        status = original['status']

        def add(name, want='reject', *, value=original, raw=None, params=args, code=200, headers=None):
            row = dict(name=action+'/'+name, action=action, params=params, want=want, code=code,
                       raw=raw if raw is not None else json.dumps(value), headers=headers or {})
            if want in STATES:
                assert want==value['status']
                row['receipt'] = {k:value[k] for k in session} if chat else value
            rows.append(row)

        add('original', status)
        add('id', value=dict(original, id=original['id']+'x'))
        add('object', value=dict(original, object='other'))
        add('wrong-time', value=dict(original, expires_at=original['expires_at']+1))
        add('missing-time', value={k:v for k,v in original.items() if k!='expires_at'})
        add('nonterminal', value=dict(original, status='active' if chat else 'pending'))
        add('spelling', value=dict(original, status='canceled'))
        add('invalid-id', 'blocked', params=dict(args, id=args['id']+'?beta=true'))
        if chat:
            add('invalid-expiry', 'blocked', params=dict(args, expires=True))
            add('lookup-instead', value=session)
            add('expired', 'expired', value=dict(original, status='expired'))
        elif complete:
            add('bad-md5', 'blocked', params=dict(args, body=dict(part_ids=parts, md5=None)))
            add('bad-part', 'blocked', params=dict(args, body=dict(part_ids=['part_short'])))
            add('extra', 'blocked', params=dict(args, body=dict(part_ids=parts, q4t_replay_only=True)))
            add('empty', 'blocked', params=dict(args, body=dict(part_ids=[])))
            add('repeated', 'completed', params=dict(args, body=dict(part_ids=parts[::-1]+parts, md5='Ab'*16)))
            add('expired-file', value=dict(original, file=dict(original['file'], created_at=original['expires_at'])))
            add('cancelled', value=dict({k:v for k,v in original.items() if k!='file'}, status='cancelled'))
            for name in ('missing-file', 'null-file', 'duplicate-file-id', 'rounded-file-bytes',
                         'exact-count', 'ttl-batch-None', 'ttl-batch-3600', 'seconds-3600.0', 'ttl-user_data-2592000'):
                saved = uploads[name]
                add(name, saved['result'], value=json.loads(saved['raw']), raw=saved['raw'],
                    params=dict(args, request=saved['spec']))
        else:
            add('expired', 'expired', value=dict(original, status='expired'))
            add('bad-request', 'blocked', params=dict(args, request=dict(args['request'], bytes=True)))
            add('completed', value=dict(original, status='completed'))
            add('stray-file', value=dict(original, file=None))
        if not chat:
            add('wrong-size', value=dict(original, bytes=original['bytes']+1))
            add('wrong-filename', value=dict(original, filename='other'))
            add('wrong-purpose', value=dict(original, purpose='vision'))
        wire = json.dumps(original)
        add('precision', raw=wire.replace(str(original['expires_at']), str(original['expires_at'])+'.00000001'))
        add('duplicate', raw=r'{"sta\u0074us":"other",'+wire[1:])
        add('cut', raw=wire[:-1])
        add('partial', headers={'content-range':'bytes 0-9/100'})
        add('media', headers={'content-type':'text/plain'})
        for code in (202,206):
            add(str(code), code=code)
        for code in (307,308,401,404,409,429,503):
            add(str(code), str(code), code=code, raw='{"error":{"message":"fixture"}}',
                headers={'location':'/unexpected'} if code in (307,308) else {})
        add('disconnect', 'lost', code=0)
        example = 'cksess_demo' if chat else 'upload_'+'1'*32
        target = dict(args, id=example)
        add('anchor', status, params=target, value=dict(original, id=example))
        add('anchor-id', params=target)
        add('anchor-lost', 'lost', params=target, code=0)
    assert len(rows)==len({r['name'] for r in rows})
    return rows
