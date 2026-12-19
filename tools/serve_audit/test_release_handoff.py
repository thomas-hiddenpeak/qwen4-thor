"""Verify generation and fallback identities before replacing the STATUS handoff."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tools.serve_audit.refresh_release_handoff import refresh


class ReleaseHandoffTest(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.root = Path(area.name)
        self.docs = self.root / 'docs'
        self.docs.mkdir()
        self.status = self.docs / 'STATUS.md'
        self.original = ('history\n\n## 当前实际默认\n\nold entry\n\n'
                         '## 全部任务进展与剩余缺口\n\n| Q02/Q03 | old |\n')
        self.status.write_text(self.original)
        self.receipt = self.docs / 'delivery.json'
        self.build = self.root / 'build'
        (self.build / 'service').mkdir(parents=True)
        (self.build / 'q4t').write_bytes(b'engine')
        (self.build / 'service/manifest.json').write_bytes(b'primary')
        self.primary = hashlib.sha256(b'primary').hexdigest()
        self.fallback = hashlib.sha256(b'fallback').hexdigest()
        self.publication = dict(status='PASS', desired='STOPPED', model_starts=0,
                                publication_revision=24, protected_files=13,
                                profile_budget_preserved=True, primary=self.primary,
                                fallback=self.fallback, engine=hashlib.sha256(b'engine').hexdigest())
        self.publish = dict(phase='stable', revision=24,
                            current={'manifest_sha256': self.primary})
        self.persist('service-publication', self.publish)
        self.versions = dict(registry={'payloads': {
            'primary': {'manifest_sha256': self.primary},
            'fallback': {'manifest_sha256': self.fallback}}})
        self.persist('version-selection', self.versions)

    def persist(self, name, policy):
        path = self.build / 'service-native-state' / name / 'policy.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'state': {'policy': policy}}))

    def run_refresh(self, stage='issued', matched=19):
        self.receipt.write_text(json.dumps(dict(stage=stage, publication=self.publication,
                                                required_methods=21, declared_methods=matched)))
        refresh(self.root, self.root, self.receipt)

    def test_deployment_conditions_follow_both_package_identities(self):
        path = self.docs / "serve-master-goals-v2.json"
        observed = {"primary": self.primary, "fallback": self.fallback}
        for role in (None, "primary", "fallback"):
            pair = observed.copy()
            if role:
                pair[role] = "f" * 64
            condition = dict(condition="Scoped prebuilt feature",
                             observed_on_revision=22, observed_packages=pair)
            legacy = {"condition": "Unreviewed legacy deployment"}
            queue = dict(registered_baseline=22,
                         conditional_deployment_blockers=[condition, legacy])
            with self.subTest(changed_role=role):
                path.write_text(json.dumps(dict(tasks=[dict(id="Q02")], execution_queue=queue)))
                self.run_refresh()
                first = path.read_bytes()
                self.run_refresh()
                self.assertEqual(path.read_bytes(), first)
                actual = json.loads(first)["execution_queue"]["conditional_deployment_blockers"]
                expected = "requires_package_review" if role else "observed_on_installed_pair"
                self.assertEqual(actual, [dict(condition, package_status=expected), legacy])

    def test_refresh_does_not_promote_source_or_pending_review(self):
        path = self.docs / 'serve-master-goals-v2.json'
        source, pending = 'source_qualified_not_in_registered_pair', 'requires_package_review'
        pair = dict(primary=self.primary, fallback=self.fallback)
        row = dict(condition='source case', observed_on_revision=24,
                   observed_packages=pair, package_status=source)
        rows = [row, dict(row, observed_on_revision=22), dict(row, package_status=pending)]
        for role in pair:
            rows.append(dict(row, observed_packages=pair | {role: 'f' * 64}))
        queue = dict(registered_baseline=24, conditional_deployment_blockers=rows)
        path.write_text(json.dumps(dict(tasks=[dict(id='Q02')], execution_queue=queue)))
        for _ in range(2):
            self.run_refresh()
            actual = json.loads(path.read_text())['execution_queue']['conditional_deployment_blockers']
            self.assertEqual([r['package_status'] for r in actual], [source] + [pending] * 4)

    def test_all_issued_receipts_refresh_idempotently(self):
        for stage in ('issued', 'device_issued_handoffs_prepared', 'stopped_default_and_operator_handoff'):
            with self.subTest(stage=stage):
                self.run_refresh(stage)
                first = self.status.read_text()
                self.run_refresh(stage)
                self.assertEqual(self.status.read_text(), first)
                self.assertTrue(first.startswith('history\n\n'))
                for token in ('rev24', self.primary, self.fallback, self.publication['engine'],
                              '21 个方法中的 19 个', '(delivery.json)'):
                    self.assertIn(token, first)

    def test_same_binary_and_packages_on_another_revision(self):
        self.persist('service-publication', self.publish | {'revision': 26})
        with self.assertRaisesRegex(ValueError, 'registration'):
            self.run_refresh()
        self.assertEqual(self.original, self.status.read_text())

    def test_issuance_without_operator_keeps_frozen_candidate_and_marks_plan_pending(self):
        matrix = self.docs / 'serve-master-goals-v2.json'
        candidate = dict(state="qualifying", registered_parent=22)
        prior = dict(publication_revision=22, hours_run=1, receipt="previous.json")
        data = dict(tasks=[dict(id="Q02")], execution_queue=dict(registered_baseline=22,
            registered_source_commit="a" * 40, registered_source_comparison="old.json",
            phase_qualification_commit="a" * 40, next_integrated_release=candidate,
            current_soak_operator=prior))
        matrix.write_text(json.dumps(data))
        self.run_refresh()
        queue = json.loads(matrix.read_bytes())["execution_queue"]
        self.assertEqual(queue["registered_baseline"], 24)
        self.assertEqual(queue["executed_soak_history"], [prior])
        self.assertEqual(queue["next_integrated_release"], candidate)
        self.assertEqual(queue["current_soak_operator"]["state"], "awaiting_verified_plan")
        self.assertNotIn("plan_sha256", queue["current_soak_operator"])
        for field in ("registered_source_commit", "phase_qualification_commit", "registered_source_comparison"):
            self.assertNotIn(field, queue)

    def test_installed_release_updates_delivery_task_and_retains_its_prior_entry(self):
        matrix = self.docs/'serve-master-goals-v2.json'
        prior = dict(revision=22, evidence='previous/delivery.json')
        other = dict(id='Q03', current_day_handoff={'revision': 22})
        matrix.write_text(json.dumps({'tasks': [
            dict(id='Q02', state='rev22_delivered_remaining_deliveries', latest_release=prior), other]}))
        self.run_refresh()
        stored = matrix.read_bytes()
        delivery, retained = json.loads(stored)['tasks']
        self.assertEqual(delivery['latest_release'], dict(
            revision=24, state='STOPPED', primary_manifest_sha256=self.primary,
            fallback_manifest_sha256=self.fallback, binary_sha256=self.publication['engine'],
            new_gpu_starts=0, evidence='delivery.json'))
        self.assertEqual(delivery['release_revision_22'], prior)
        self.assertEqual(delivery['state'], 'rev24_delivered_remaining_deliveries')
        self.assertEqual(retained, other)
        self.assertNotIn('长稳计划已交接', self.status.read_text())
        self.run_refresh()
        self.assertEqual(matrix.read_bytes(), stored)
        self.persist('service-publication', self.publish | {'phase': 'prepared'})
        with self.assertRaisesRegex(ValueError, 'registration'):
            self.run_refresh()
        self.assertEqual(matrix.read_bytes(), stored)

    def test_inflight_publication_preserves_handoff(self):
        self.persist('service-publication', self.publish | {'phase': 'prepared'})
        with self.assertRaisesRegex(ValueError, 'registration'):
            self.run_refresh()
        self.assertEqual(self.original, self.status.read_text())

    def test_registration_must_bind_both_payloads(self):
        for role in ('primary', 'fallback'):
            with self.subTest(role=role):
                versions = json.loads(json.dumps(self.versions))
                versions['registry']['payloads'][role]['manifest_sha256'] = '0' * 64
                self.persist('version-selection', versions)
                with self.assertRaisesRegex(ValueError, 'registration'):
                    self.run_refresh()
                self.assertEqual(self.original, self.status.read_text())

    def test_candidate_and_invalid_method_counts_preserve_handoff(self):
        for stage, count in [('candidate', 19), ('issued', 22), ('issued', True)]:
            with self.subTest(stage=stage, count=count):
                with self.assertRaises(ValueError):
                    self.run_refresh(stage, count)
                self.assertEqual(self.original, self.status.read_text())


if __name__ == '__main__':
    unittest.main()
