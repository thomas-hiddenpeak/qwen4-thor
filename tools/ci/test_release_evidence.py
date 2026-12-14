"""Read-only release planning over disposable Git history."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from tools.ci import release_evidence as evidence


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name)
        self.git('init', '-q')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'user.name', 'Test fixture')
        self.git('config', 'commit.gpgsign', 'false')
        self.first = 'docs/evidence/one/change-validation.json'
        self.other = 'docs/evidence/two/change-validation.json'
        self.name = 'tools/name [one].py'
        self.proof = 'docs/evidence/one/verify.py'
        observation = 'docs/evidence/one/result.json'
        self.pin = self.write(self.name, b'original')
        self.result = self.write(self.proof, b'raise RuntimeError("never execute a receipt")')
        self.row = dict(level=2, inputs={self.name: self.pin, 'tools/absent': 'deleted'},
                        artifacts={self.proof: self.result, observation: self.write(observation, {})},
                        verify=self.proof)
        self.write(self.first, self.row)
        self.queue = dict(condition='one', source_qualified=self.first[5:],
                          nested=dict(reused=self.first[5:]))
        self.plan()
        self.base = self.commit()

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.repo).decode().strip()

    def commit(self):
        self.git('add', '--all')
        self.git('commit', '--quiet', '-m', 'fixture')
        return self.git('rev-parse', 'HEAD')

    def write(self, name, value):
        path = self.repo/name
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = value if isinstance(value, bytes) else json.dumps(value).encode()
        path.write_bytes(raw)
        return sha256(raw).hexdigest()

    def plan(self):
        self.write(evidence.GOALS, dict(execution_queue=dict(
            conditional_deployment_blockers=[self.queue])))

    def test_nested_duplicates_and_working_copy_are_independent(self):
        self.write(self.name, b'not committed')
        result = evidence.review(self.repo, self.base)
        self.assertEqual(result['groups'][0]['receipts'], [self.first])
        self.assertEqual(result['receipts'][self.first]['changed_inputs'], [])
        self.assertEqual(result['receipts'][self.first]['changed_artifacts'], [])
        self.assertEqual(result['current_input_references'], {})

    def test_shallow_clone_with_matching_bytes_cannot_attribute_issuance(self):
        self.write('unrelated', b'unrelated')
        tip = self.commit()
        clone = self.repo/'shallow'
        self.git('clone', '--quiet', '--depth=1', self.repo.as_uri(), str(clone))
        with self.assertRaisesRegex(ValueError, 'full Git history'):
            evidence.review(clone, tip)

    def test_verifier_without_recorded_result_is_not_a_receipt(self):
        self.write(self.first, dict(self.row, artifacts={self.proof: self.result}))
        with self.assertRaisesRegex(ValueError, 'Malformed evidence'):
            evidence.review(self.repo, self.commit())

    def test_supplement_does_not_replace_the_original_qualification(self):
        new = self.write(self.name, b'new input')
        self.write(self.other, dict(self.row, inputs={self.name:new}, level=1))
        head = self.commit()
        result = evidence.review(self.repo, head)
        self.assertEqual(result['current_input_references'], {self.name:[]})
        result = evidence.review(self.repo, head, [self.other])
        self.assertEqual(result['current_input_references'], {self.name:[self.other]})
        self.assertEqual(result['receipts'][self.first]['changed_inputs'], [self.name])
        self.assertEqual(result['receipts'][self.first]['commit'], self.base)
        self.assertEqual(result['receipts'][self.first]['level'], 2)
        self.assertEqual(result['receipts'][self.other]['level'], 1)

    def test_missing_inputs_revived_paths_and_replaced_results_are_reported(self):
        (self.repo/self.name).unlink()
        self.write('tools/absent', b'reintroduced')
        self.write(self.proof, b'replaced proof')
        result = evidence.review(self.repo, self.commit())
        row = result['receipts'][self.first]
        self.assertEqual(row['changed_inputs'], ['tools/absent',self.name])
        self.assertEqual(row['changed_artifacts'], [self.proof])

    def test_original_digest_mismatch_fails_even_if_current_bytes_agree(self):
        self.row['inputs'][self.name] = sha256(b'future').hexdigest()
        self.write(self.first, self.row)
        self.commit()
        self.write(self.name, b'future')
        with self.assertRaisesRegex(ValueError, 'Original input'):
            evidence.review(self.repo, self.commit())

    def test_nonregular_inputs_and_mutable_references_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'exact source commit'):
            evidence.review(self.repo, 'HEAD')
        target = self.repo/self.name
        target.unlink()
        target.symlink_to('elsewhere')
        with self.assertRaisesRegex(ValueError, 'regular file'):
            evidence.review(self.repo, self.commit())

    def test_unsafe_path_and_unqualified_group_are_not_ignored(self):
        with self.assertRaisesRegex(ValueError, 'repository path'):
            evidence.review(self.repo, self.base, ['docs/evidence/../change-validation.json'])
        self.queue = dict(condition='missing')
        self.plan()
        with self.assertRaisesRegex(ValueError, 'No source qualification'):
            evidence.review(self.repo, self.commit())
