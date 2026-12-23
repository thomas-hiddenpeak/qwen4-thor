"""Verify released-file continuity against the two original capacity receipts."""
import copy
import unittest

from tools.serve_audit import vector_file_handoff as files
from tools.serve_responses import vector_file_profiles as profiles
from tools.serve_service import package


class VectorFileHandoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        roles = package.read(profiles.PROOF.with_name('capacity.json'))['roles']
        cls.primary = roles['primary']['sdk']
        cls.light = roles['light']['sdk']
        cls.document = files.source_document()

    def test_original_reopened_after_capacity_change(self):
        files.check(self.primary, 'primary', self.document)
        files.check(self.light, 'light', self.document, self.primary)

    def test_rejects_changed_tenant_file_or_download(self):
        for index, key, value in (
                (0, 'id', 'file_other'), (0, 'attributes', {'revision': 628}),
                (7, 'sha256', '0' * 64)):
            with self.subTest(index=index, key=key), self.assertRaises(RuntimeError):
                changed = copy.deepcopy(self.light)
                exchange = changed['exchanges'][index]
                for projection in (exchange['parsed'], exchange['wire']['reply']):
                    projection[key] = value
                files.check(changed, 'light', self.document, self.primary)
        with self.assertRaises(RuntimeError):
            changed = copy.deepcopy(self.light)
            changed['exchanges'][1]['wire']['status'] = 200
            files.check(changed, 'light', self.document, self.primary)

    def test_rejects_reused_request_and_altered_filter(self):
        changed = copy.deepcopy(self.light)
        changed['exchanges'][0]['wire']['trace'] = self.primary['exchanges'][0]['wire']['trace']
        with self.assertRaises(RuntimeError):
            files.check(changed, 'light', self.document, self.primary)
        changed = copy.deepcopy(self.light)
        changed['exchanges'][3]['wire']['body']['filters'] = {'type': 'and', 'filters': []}
        with self.assertRaises(RuntimeError):
            files.check(changed, 'light', self.document, self.primary)
