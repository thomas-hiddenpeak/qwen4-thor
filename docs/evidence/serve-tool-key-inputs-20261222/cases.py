"""Build replay-only lookups without a known follow-up ID or speculative write."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / 'serve-partial-sync-inputs-20261222'
FIXED = HERE.parent / 'serve-fixed-parent-inputs-20261222'
WIRE = HERE.parent / 'serve-tool-followup-recovery-20261221'


def cases():
    known = runpy.run_path(str(FIXED / 'cases.py'))
    project = known['cases']()['project']
    video = runpy.run_path(str(known['VIDEO'] / 'cases.py'))['cases']()
    split = runpy.run_path(str(BASE / 'cases.py'))['cases']()
    wire = runpy.run_path(str(WIRE / 'cases.py'))['cases']()
    recorded = wire['rows']['video/key']
    assert recorded['body'] == video['capture']['body']
    samples = {}

    def add(name, case, outcome=None, calls=None):
        row = deepcopy(case)
        row['capabilities'] = deepcopy(wire['capabilities'])
        row['key'] = 'lookup-' + name.replace('/', '-')
        if row['body'].get('stream'):
            assert row['rid'] == recorded['rid'] and row['reply']['id'] == row['rid']
            row['reply'] = recorded['reply']
        if outcome is not None:
            row['outcome'] = outcome
            row['calls'] = calls
        samples[name] = row
        return row

    for decision in ('allow', 'deny'):
        for key in ('captured', 'mixed', 'approval-only', 'ref-implicit', 'disconnect', 'prewarm',
                    'wrong-args', 'wrong-result', 'foreign-snapshot', 'wrong-page', 'not-stored'):
            add(decision + '/' + key, project[decision + '/' + key])
        add(decision + '/snapshot', project[decision + '/captured'])
    for key in ('capture', 'snapshot', 'references', 'omitted', 'null', 'program', 'disconnect',
                'early-end', 'extra', 'concurrent-insert', 'wrong-value', 'budget', 'local-binding'):
        add('video/' + key, video[key])
    for key in ('sync/file', 'sync/omitted', 'sync/two-appends', 'sync/missing', 'sync/wrong-order',
                'mixed/async-first', 'mixed/sync-across-batches'):
        add('split/' + key, split[key])

    base = project['allow/captured']
    add('receipt/no-support', base, 'rejected', 0)['capabilities'] = {}
    add('receipt/key', base, 'rejected', 0)['key'] = 'bad key'
    add('receipt/unmarked', base, 'rejected', 0)['body']['q4t_replay_only'] = False
    add('receipt/conflict', base, 'conflict', 1).update(status=409,
        reply=dict(error=dict(code='stored_write_outcome_unknown', message='Unknown outcome')))
    add('receipt/dropped', base, 'disconnect', 1)['reply'] = 'disconnect'
    add('receipt/truncated', video['capture'], 'rejected', 1)['reply'] = recorded['first']
    changed = add('receipt/parent', base, 'rejected', 1)
    changed['reply']['id'] = changed['source']['resource']['id']
    add('receipt/changed', base, 'rejected', 1)['reply']['previous_response_id'] = 'resp_other'
    pending = add('receipt/queued', base, 'pending', 1)
    pending['body']['background'] = True
    pending['reply'].update(background=True, status='queued', output=[], completed_at=None, usage=None)
    # Conversation writes do not carry a previous_response_id. The pending
    # response must still differ from the parent known to the application.
    current = deepcopy(video['capture'])
    current['body'].pop('stream_options')
    current['body'].update(background=True, stream=False)
    current['reply'].update(background=True, status='queued', output=[], completed_at=None, usage=None)
    add('receipt/queued-conversation', current, 'pending', 1)
    same = add('receipt/queued-parent', current, 'rejected', 1)
    same['reply']['id'] = same['source']['resource']['id']
    foreground = add('receipt/queued-foreground', current, 'rejected', 1)
    foreground['body']['background'] = foreground['reply']['background'] = False
    stale = add('receipt/truncated-parent', video['capture'], 'rejected', 1)
    assert recorded['first'].count(stale['rid']) == 1
    stale['reply'] = recorded['first'].replace(stale['rid'], stale['source']['resource']['id'])
    return samples
