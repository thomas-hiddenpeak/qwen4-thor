"""Reject receipts with incorrect call direction, ownership, or recording continuity."""
import copy
import unittest

from tools.serve_live import outbound_profiles as profiles


def sample(owner, previous=None, *, recording=True):
    other = 'beta' if owner == 'alpha' else 'alpha'
    letter = '1' if owner == 'alpha' else '2'
    sid = 'live_'+letter*32
    base = '/v1/live/sessions/'+sid
    source = '/v1/live/sessions'
    requests = [(owner, 'POST', source, 201), (owner, 'WSS', base+'/attach', 101),
                (owner, 'POST', base+'/hangup', 200), (other, 'GET', base+'/content', 404),
                (owner, 'GET', base+'/content', 200 if recording else 404)]
    if not recording:
        requests.insert(0, (owner, 'POST', source, 403))
    restored = None
    if previous:
        path = source+'/'+previous['session_id']+'/content'
        requests[:0] = [(owner, 'GET', path, 404), (other, 'GET', path, 200 if recording else 404)]
        restored = dict(session_id=previous['session_id'])
        if recording:
            restored.update(sha256=previous['recording']['sha256'], size=previous['recording']['size'])
        else:
            restored['owner_status'] = 404
    received, sent = [dict(hz=freq,peak=8990,cross=4) for freq in profiles.actor.TONES[owner]]
    result = dict(session_id=sid, owner=owner, received=received, sent=sent, previous=restored,
                recording=dict(sha256=letter*64,frames=24000,size=96044,left=received,right=sent),
                carrier=['INVITE','180','200','ACK','BYE','200'],
                requests=[dict(client=c,method=m,path=p,status=s,request_id=f'req-{i:032x}')
                          for i,(c,m,p,s) in enumerate(requests)],
                events=[dict(type='transport.'+t,id=f'event_{i:032x}')
                        for i,t in enumerate(('ringing','answered'))])
    if not recording:
        result.update(recording=None, recording_denied=dict(code='live_recording_disabled', param='session.store'))
    return result


class OutboundReceipt(unittest.TestCase):
    def setUp(self):
        self.primary = sample('alpha')
        self.light = sample('beta', self.primary)

    def test_two_registered_roles_and_restore(self):
        profiles.verify_call(self.primary,'alpha')
        profiles.verify_call(self.light,'beta',self.primary)

    def test_disabled_recording_keeps_both_media_directions_across_recovery(self):
        first = sample('alpha', recording=False)
        next_call = sample('beta', first, recording=False)
        profiles.verify_call(first, 'alpha', recording=False)
        profiles.verify_call(next_call, 'beta', first, recording=False)
        next_call['sent']['peak'] = 0
        with self.assertRaisesRegex(RuntimeError, 'audio direction'):
            profiles.verify_call(next_call, 'beta', first, recording=False)

    def test_disabled_mode_requires_denial_and_absence_of_content(self):
        first = sample('alpha', recording=False)
        for field, value in [('recording', self.primary['recording']),
                             ('recording_denied', dict(code='not_found'))]:
            with self.subTest(field=field), self.assertRaisesRegex(RuntimeError, 'reject recording'):
                profiles.verify_call(dict(first, **{field:value}), 'alpha', recording=False)
        row = sample('beta', first, recording=False)
        row['requests'][1]['status'] = 200
        with self.assertRaisesRegex(RuntimeError, 'Scoped requests'):
            profiles.verify_call(row, 'beta', first, recording=False)

    def test_upgrade_receipt_matches_the_deployed_ingress(self):
        with self.assertRaisesRegex(RuntimeError, 'Scoped requests'):
            profiles.verify_call(self.primary, 'alpha', secure_ingress=False)
        self.primary['requests'][1]['method'] = 'WS'
        profiles.verify_call(self.primary, 'alpha', secure_ingress=False)
        with self.assertRaisesRegex(RuntimeError, 'Scoped requests'):
            profiles.verify_call(self.primary, 'alpha', secure_ingress=True)

    def test_stale_recording_or_different_owner_is_rejected(self):
        for key, value in [('session_id',self.light['session_id']),('sha256','0'*64),('size',44)]:
            row = copy.deepcopy(self.light)
            row['previous'][key] = value
            with self.assertRaisesRegex(RuntimeError, 'restored recording'):
                profiles.verify_call(row,'beta',self.primary)
        self.light['requests'][0]['client'] = 'alpha'
        with self.assertRaisesRegex(RuntimeError, 'Scoped requests'):
            profiles.verify_call(self.light,'beta',self.primary)

    def test_crossed_channels_and_silent_carrier_are_rejected(self):
        row = copy.deepcopy(self.primary)
        row['recording']['left'], row['recording']['right'] = row['recording']['right'], row['recording']['left']
        with self.assertRaisesRegex(RuntimeError, 'audio direction'):
            profiles.verify_call(row,'alpha')
        self.primary['sent']['peak'] = 0
        with self.assertRaisesRegex(RuntimeError, 'audio direction'):
            profiles.verify_call(self.primary,'alpha')

    def test_missing_terminal_or_reused_http_identity_is_rejected(self):
        row = copy.deepcopy(self.primary)
        row['carrier'].pop()
        with self.assertRaisesRegex(RuntimeError, 'Signaling'):
            profiles.verify_call(row,'alpha')
        self.primary['requests'][-1]['request_id'] = self.primary['requests'][0]['request_id']
        with self.assertRaisesRegex(RuntimeError, 'Distinct HTTP'):
            profiles.verify_call(self.primary,'alpha')

    def test_identical_bytes_cannot_prove_two_distinct_calls(self):
        self.light['recording']['sha256'] = self.primary['recording']['sha256']
        with self.assertRaisesRegex(RuntimeError, 'Independent'):
            profiles.verify_call(self.light,'beta',self.primary)
