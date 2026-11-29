"""Check that similar-looking profile receipts cannot replace the original SDK handoff."""
import copy
import unittest

from tools.serve_responses import metadata_filter_profiles as filters
from tools.serve_service import package


class MetadataProfileTest(unittest.TestCase):
    def setUp(self):
        run = package.read(filters.PROOF)
        # Use the real device receipt to cover prepares and restores independently.
        # Replayed traces only exercise receipt validation.
        rows = run['requests']
        deletion = next(i for i, row in enumerate(rows) if row['method'] == 'DELETE')
        common = dict(sdk=run['sdk'], ids=run['records'], records=4, answer=run['independent_chat'])
        self.primary = dict(common, action='prepare', requests=rows[:deletion]+rows[-1:])
        light = [dict(r, trace='replayed-'+r['trace']) for r in rows[4:]]
        self.light = dict(common, action='restore', requests=light)

    def test_original_ids_and_sorted_wire_outcomes(self):
        filters.check(self.primary, 'primary')
        filters.check(self.light, 'light', self.primary)

    def test_restore_requires_an_actual_predecessor(self):
        with self.assertRaises(RuntimeError):
            filters.check(self.light, 'light')
        damaged = dict(self.primary, ids=dict(self.primary['ids'], chat='chatcmpl-other'))
        with self.assertRaises(RuntimeError):
            filters.check(self.light, 'light', damaged)

    def test_each_negative_filter_and_tenant_must_be_observed(self):
        cases = ((0, 'target_bytes', 25), (0, 'target_sha256', 'missing'),
                 (1, 'target_sha256', self.light['requests'][0]['target_sha256']),
                 (2, 'tenant', 'owner'), (8, 'status', 200))
        for i, k, v in cases:
            with self.subTest(index=i, field=k):
                changed = copy.deepcopy(self.light)
                changed['requests'][i][k] = v
                with self.assertRaises(RuntimeError):
                    filters.check(changed, 'light', self.primary)

    def test_read_and_cleanup_need_independent_request_ids(self):
        changed = copy.deepcopy(self.light)
        changed['requests'][1]['trace'] = changed['requests'][0]['trace']
        with self.assertRaises(RuntimeError):
            filters.check(changed, 'light', self.primary)
        changed = copy.deepcopy(self.light)
        changed['requests'][0]['trace'] = self.primary['requests'][0]['trace']
        with self.assertRaises(RuntimeError):
            filters.check(changed, 'light', self.primary)
        changed = copy.deepcopy(self.light)
        changed['requests'].pop(-2)
        with self.assertRaises(RuntimeError):
            filters.check(changed, 'light', self.primary)
