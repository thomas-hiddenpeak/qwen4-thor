import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tools.ci import release_conditions as audit


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class ConditionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.old = dict(status='PASS', publication_revision=8, engine=sha('old'),
                        primary=sha('primary'), fallback=sha('fallback'))
        self.prior = dict(status='PASS', publication=self.old)
        self.packages = {}
        roles = {}
        for role in ('primary', 'fallback'):
            shell = dict(source_manifest_sha256=sha(role + '-src'))
            row = dict(role=role, parent=self.old[role], binary=sha(role + '-bin'),
                       manifest_sha256=sha(role + '-new'), protocol=sha(role + '-protocol'),
                       shell=shell)
            roles[role] = dict(manifest=row['manifest_sha256'], engine=row['binary'],
                               protocol=row['protocol'], inputs=shell['source_manifest_sha256'])
            self.packages[role] = row
        publication = dict(status='PASS', publication_revision=10, engine=roles['primary']['engine'],
                           **{k: v['manifest'] for k, v in roles.items()})
        self.issued = dict(status='PASS', publication=publication, previous=self.old.copy())
        self.queue, self.pins, self.proofs = [], {}, []
        for key in ('stream', 'tools', 'common'):
            name = f'evidence/{key}/change-validation.json'
            path = self.root / 'docs' / name
            path.parent.mkdir(parents=True)
            path.write_text(key)
            self.pins['docs/' + name] = sha(key)
            if key != 'common':
                self.queue.append(dict(condition='Long description for ' + key, observed_on_revision=8,
                                       observed_packages={r: self.old[r] for r in roles},
                                       source_qualified=name, nested=['evidence/common/change-validation.json']))
                self.proofs.insert(0, dict(key=key, condition='Short name', roles=copy.deepcopy(roles),
                                           receipts=['docs/evidence/common/change-validation.json',
                                                     'docs/' + name]))
        self.issued['qualification'] = dict(packages_sha256=sha(json.dumps(self.packages)))
        self.issued['inherited_sdk_and_host_sources'] = sha(json.dumps(dict(source_receipts=self.pins)))

    def check(self, *, issued=False):
        for name, obj in (('conditions', self.proofs), ('packages', self.packages),
                          ('source-reuse', dict(source_receipts=self.pins))):
            (self.root / (name + '.json')).write_text(json.dumps(obj))
        return audit.match(self.queue, self.prior, self.root,
                           issued=self.issued if issued else None, root=self.root)

    def test_order_labels_and_shared_evidence(self):
        report = self.check()
        self.assertEqual([g['key'] for g in report['groups']], ['stream', 'tools'])
        self.assertEqual(report['source_receipts'], self.pins)
        self.assertIsNone(report['issued_revision'])
        self.assertEqual(self.check(issued=True)['issued_revision'], 10)

    def test_uncovered_item(self):
        self.proofs.pop()
        with self.assertRaisesRegex(ValueError, 'unique package proof'):
            self.check()

    def test_extra_proof(self):
        self.queue.pop()
        with self.assertRaisesRegex(ValueError, 'Unmatched'):
            self.check()

    def test_same_proof_assigned_twice(self):
        self.queue[1] = self.queue[0]
        with self.assertRaisesRegex(ValueError, 'unique package proof'):
            self.check()

    def test_ambiguity_or_duplicate(self):
        for field in ('key', 'receipts'):
            with self.subTest(field=field):
                original = self.proofs[1][field]
                self.proofs[1][field] = self.proofs[0][field]
                with self.assertRaises(ValueError):
                    self.check()
                self.proofs[1][field] = original

    def test_partial_group(self):
        del self.queue[1]['nested']
        with self.assertRaisesRegex(ValueError, 'unique package proof'):
            self.check()

    def test_stale_requirement(self):
        self.queue[0]['observed_on_revision'] -= 1
        with self.assertRaisesRegex(ValueError, 'another package pair'):
            self.check()

    def test_swapped_parent(self):
        self.packages['fallback']['parent'] = self.old['primary']
        with self.assertRaisesRegex(ValueError, 'lineage'):
            self.check()

    def test_corrupt_binding(self):
        for field in ('engine', 'manifest', 'protocol', 'inputs'):
            with self.subTest(field=field):
                role = self.proofs[0]['roles']['fallback']
                old = role[field]
                role[field] = sha('another')
                with self.assertRaisesRegex(ValueError, 'sealed identities'):
                    self.check()
                role[field] = old

    def test_changed_receipt(self):
        (self.root / next(iter(self.pins))).write_text('different')
        with self.assertRaisesRegex(ValueError, 'changed source receipt'):
            self.check()

    def test_alias_for_pinned_receipt(self):
        path = self.root / next(iter(self.pins))
        other = path.rename(self.root / 'same-content')
        path.symlink_to(other)
        with self.assertRaisesRegex(ValueError, 'changed source receipt'):
            self.check()

    def test_incomplete_issuance(self):
        self.issued['publication']['status'] = 'PENDING'
        with self.assertRaisesRegex(ValueError, 'successful publication'):
            self.check(issued=True)

    def test_unbound_package_record(self):
        self.packages['primary']['manager'] = 'other'
        with self.assertRaisesRegex(ValueError, 'does not bind'):
            self.check(issued=True)

    def test_unbound_source_record(self):
        self.pins['unrelated'] = sha('new record')
        with self.assertRaisesRegex(ValueError, 'does not bind'):
            self.check(issued=True)

    def test_wrong_issued_pair_or_parent(self):
        for obj, field in (('publication', 'fallback'), ('publication', 'engine'),
                           ('previous', 'primary'), ('publication', 'publication_revision')):
            with self.subTest(obj=obj, field=field):
                before = self.issued[obj][field]
                self.issued[obj][field] = 8 if field == 'publication_revision' else sha('wrong')
                with self.assertRaisesRegex(ValueError, 'reviewed transition'):
                    self.check(issued=True)
                self.issued[obj][field] = before
