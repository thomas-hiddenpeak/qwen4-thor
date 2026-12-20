"""Derive first sends and separate GETs from the four archived task resources."""
import json
from pathlib import Path
import runpy

OLD = runpy.run_path(str(Path(__file__).resolve().parent.parent/'serve-cancellation-readback-20261220/cases.py'))
# Successful POST states, independent of the wider set observable on GET.
DIRECT = {
    'batch': {'cancelled': 'cancelled', 'cancelling': 'pending', 'finalizing': 'pending'},
    'evals': {'canceled': 'cancelled'},
    'thread': {'cancelled': 'cancelled', **dict.fromkeys(('completed', 'failed', 'expired', 'incomplete'),
                                                        'other_terminal')},
    'vector': {'cancelled': 'cancelled', 'in_progress': 'pending', 'completed': 'other_terminal',
               'failed': 'other_terminal'},
}


def outcome(reply, state):
    return dict(id=reply['id'], object=reply['object'], status=reply['status'], state=state)


def cases():
    samples = []
    originals = OLD['fixtures']()
    for label, (route, parent, leaf, _) in OLD['ROUTES'].items():
        rows = {row['name'].split('/')[1]: row for row in originals if row['group'] == label}
        record = rows['cancelled']
        stopped = record['reply']
        beta = record['beta']

        def add(name, reply, want, *, code=200, raw=None, headers=None, target=record['target'], read=None):
            sample = dict(name=label+'/'+name, target=target, beta=beta, code=code, want=want,
                          raw=json.dumps(reply) if raw is None else raw, headers=headers or {})
            if want in ('pending', 'cancelled', 'other_terminal'):
                sample['receipt'] = outcome(reply, want)
            if read:
                sample['read'] = outcome(reply, read)
            samples.append(sample)

        for name, row in rows.items():
            code = row['fault']
            reply = row['reply']
            if code == 'lost':
                add(name, reply, 'lost', code=0)
            elif code >= 300:
                headers = {'location': '/unexpected'} if code in (307, 308) else {}
                add(name, reply, str(code), code=code, headers=headers)
            else:
                want = row['state']
                if want != 'reject':
                    want = DIRECT[label].get(reply['status'], 'reject')
                    add('read-'+name, reply, 'read-'+row['state'], code=0, read=row['state'])
                add(name, reply, want, code=code, raw=row.get('wire'))

        for status in ('queued', 'validating', 'cancelling', 'in_progress', 'finalizing',
                       'expired', 'completed', 'incomplete', 'requires_action'):
            add('status-'+status, dict(stopped, status=status), DIRECT[label].get(status, 'reject'))
        for code in (401, 409):
            add(str(code), dict(error=dict(message='fixture')), str(code), code=code)
        add('partial', stopped, 'reject', headers={'content-range': 'bytes 0-9/100'})
        add('broken', stopped, 'reject', raw='{"id":')
        add('query', stopped, 'blocked', target=record['target']+'?beta=true')

        # Stable public examples for the guide. Keep captured IDs out of the CLI.
        ids = {leaf: stopped['id'].split('_')[0]+'_demo'}
        if parent:
            ids[parent] = stopped[parent].split('_')[0]+'_demo'
        target = route.format(**ids)+'/cancel'
        ok = dict(stopped, id=ids[leaf], **({parent: ids[parent]} if parent else {}))
        add('anchor', ok, 'cancelled', target=target)
        add('anchor-id', dict(ok, id='other'), 'reject', target=target)
        add('disconnect', ok, 'lost', target=target, code=0)
    assert len({r['name'] for r in samples}) == len(samples)
    return samples
