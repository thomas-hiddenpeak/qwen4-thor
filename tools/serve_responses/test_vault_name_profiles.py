"""Exercise names and cross-capacity ownership against the original Thor receipts."""
import copy
import unittest

from tools.serve_responses import vault_name_profiles as vaults
from tools.serve_service import package


class VaultNameProfiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        roles = package.read(vaults.PROOF.with_name('capacity.json'))['roles']
        cls.primary = roles['primary']['sdk']
        cls.light = roles['light']['sdk']

    def test_actual_handoff(self):
        vaults.check(self.primary, 'primary')
        vaults.check(self.light, 'light', self.primary)

    def test_both_ids_names_and_original_marker(self):
        for field in ('vault', 'credential', 'marker',
                      'vault_name_sha256', 'credential_name_sha256'):
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                changed = dict(self.light)
                value = changed[field]
                changed[field] = value[:-1] + ('1' if value[-1] == '0' else '0')
                vaults.check(changed, 'light', self.primary)

    def test_isolation_rejection_and_unique_request_id(self):
        for index, field, value in (
            (2, 'tenant', 'owner'), (2, 'status', 200), (3, 'status', 200),
            (0, 'trace', self.primary['requests'][0]['trace']),
            (7, 'method', 'GET'),
        ):
            with self.subTest(index=index, field=field), self.assertRaises(RuntimeError):
                changed = copy.deepcopy(self.light)
                changed['requests'][index][field] = value
                vaults.check(changed, 'light', self.primary)
