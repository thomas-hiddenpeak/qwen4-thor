"""Check the evidence for the original vault on both server capacities."""
import copy
import unittest

from tools.serve_responses import vault_metadata_profiles as vaults
from tools.serve_service import package


class VaultMetadataProfiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        receipt = package.read(vaults.PROOF.with_name('capacity.json'))
        cls.primary = receipt['roles']['primary']['sdk']
        cls.light = receipt['roles']['light']['sdk']

    def test_issued_predecessor_and_full_metadata(self):
        vaults.check(self.primary, 'primary')
        vaults.check(self.light, 'light', self.primary)

    def test_different_resource_or_partial_metadata(self):
        for key, value in [('id', 'vault_different'), ('fields', 16),
                           ('metadata_sha256', '0'*64)]:
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                vaults.check(dict(self.light, **{key: value}), 'light', self.primary)

    def test_reused_trace_and_missing_rejections(self):
        for index, key, value in [(0, 'trace', self.primary['requests'][0]['trace']),
                                  (1, 'status', 200), (2, 'status', 200),
                                  (8, 'method', 'GET')]:
            with self.subTest(index=index), self.assertRaises(RuntimeError):
                item = copy.deepcopy(self.light)
                item['requests'][index][key] = value
                vaults.check(item, 'light', self.primary)

    def test_small_creation_cannot_qualify(self):
        item = copy.deepcopy(self.primary)
        item['requests'][0]['sent_bytes'] = 80
        with self.assertRaises(RuntimeError):
            vaults.check(item, 'primary')
