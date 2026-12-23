import copy
import unittest

from tools.serve_responses import chatkit_ticket_profiles as tickets


def observation(name):
    issue = name == 'primary'
    return dict(profile=name, version='7.47.0', answer='5' if issue else '42',
                traces=[dict(status=status, trace=name+str(i))
                        for i, status in enumerate(tickets.STATUSES[name])],
                browser_state_sha256='a'*64, owner_issuer_sha256='b'*64,
                peer_issuer_sha256=('c' if issue else 'd')*64,
                forwarding_sha256=('e' if issue else 'f')*64,
                **({'bytes': 4194304} if issue else {'action': 'issued 622'}))


class BrowserHandoffTests(unittest.TestCase):
    def test_original_credential_and_independent_revocation(self):
        primary = observation('primary')
        light = observation('light')
        tickets.check(light, 'light', primary)
        for key, value in [('browser_state_sha256', '7'*64), ('owner_issuer_sha256', '8'*64),
                           ('peer_issuer_sha256', primary['peer_issuer_sha256']),
                           ('forwarding_sha256', primary['forwarding_sha256'])]:
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                tickets.check(dict(light, **{key:value}), 'light', primary)

    def test_receipt_rejects_missing_denials_shared_traces_and_plaintext(self):
        primary = observation('primary')
        for field in ('status', 'trace', 'secret'):
            light = copy.deepcopy(observation('light'))
            if field == 'status':
                light['traces'][1]['status'] = 200
            elif field == 'trace':
                light['traces'][0]['trace'] = primary['traces'][0]['trace']
            else:
                light['retained'] = {'secret': 'fixture'}
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                tickets.check(light, 'light', primary)
