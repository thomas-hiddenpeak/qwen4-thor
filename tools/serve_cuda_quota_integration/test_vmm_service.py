"""Offline checks for the single-client probe, never touches CUDA."""
import unittest

from tools.serve_cuda_quota_integration.vmm_service import validate


class ReceiptTests(unittest.TestCase):
    ready = 'ready 401 1 111862832'
    owner = 'sample 134217728 access 0 N 100 80 80 80 100'
    denied = 'sample 134217728 import 2 N' + ' 111862832' * 5
    discard = 'discard 134217728 111862832 111862832'
    small = 'sample 16777216 access 0 Y 111862832 95085616 95085616 95085616 111862832'

    def test_refusal_must_be_during_import(self):
        validate('refuse', self.ready, self.owner, self.denied)
        for incorrect in (self.denied.replace('import', 'map'),
                          self.denied.replace(' 2 ', ' 1 '), self.discard):
            with self.assertRaises(ValueError):
                validate('refuse', self.ready, self.owner, incorrect)

    def test_guard_requires_discard_before_import_and_known_capacity(self):
        validate('guard', self.ready, self.owner, self.discard)
        for ready, reply in [(self.ready, self.denied), ('ready 401 1 134217728', self.discard),
                             ('ready 401 1 0', self.discard)]:
            with self.assertRaises(ValueError):
                validate('guard', ready, self.owner, reply)

    def test_both_parties_confirm_small_transfer_and_last_release(self):
        owner = self.owner.replace('134217728', '16777216').replace(' N ', ' Y ')
        validate('small', self.ready, owner, self.small)
        for original, reply in [(owner.replace(' Y ', ' N '), self.small),
                                (owner, self.small[:-1] + '0'),
                                (owner, self.small.replace('95085616', '111862832', 1))]:
            with self.assertRaises(ValueError):
                validate('small', self.ready, original, reply)
