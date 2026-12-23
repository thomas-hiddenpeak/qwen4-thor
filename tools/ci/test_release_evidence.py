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

    def test_unclassified_l2_cannot_disappear_from_both_channels(self):
        record = dict(status='PASS', publication=dict(status='PASS', publication_revision=4,
                                                      primary='a' * 64, fallback='b' * 64))
        queue = dict(source_condition_version=2, registered_baseline=4,
                     conditional_deployment_blockers=[])
        item = dict(issue=11, level=2, installed=False, evidence='evidence/one/README.md')

        def check(**cases):
            return evidence.deployment_conditions(dict(queue, **cases), record, self.fail)

        for changes in ({}, dict(state=''), dict(state='pending'), dict(state='accepted_source_example'),
                        dict(delivery_channel='standalone_readers'),
                        dict(state='accepted_source_example', delivery_channel='unknown'),
                        dict(issue=True), dict(installed=0), dict(level=2.0), dict(installed=True),
                        dict(level=1, delivery_channel='source_example')):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, 'L2'):
                check(history=dict(item, **changes))
        for issue in ('11', True, None):
            with self.subTest(issue=issue), self.assertRaisesRegex(ValueError, 'L2 delivery identity'):
                check(history=dict(level=2, issue=issue, evidence='evidence/prompt/README.md'))
        self.assertEqual(check(note=dict(issue='historical deployment note')), [])
        for field in ('issue', 'installed', 'level'):
            with self.assertRaisesRegex(ValueError, 'L2'):
                check(history={k: v for k, v in item.items() if k != field})
        external = dict(item, state='accepted_source_example', delivery_channel='source_example')
        readers = dict(item, issue=12, state='accepted_on_primary', delivery_channel='standalone_readers')
        self.assertEqual(check(example=external, reader=readers, client=dict(item, level=1),
                               historical=dict(level=2), shipped=dict(item, issue=13, installed=True, state='registered')), [])
        with self.assertRaisesRegex(ValueError, 'identity'):
            check(example=external, duplicate=external)
        pending = dict(item, state='source_verified_pending_integrated_release', evidence=self.first[5:])
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            check(history=dict(pending, delivery_channel='source_example'))
        with self.assertRaisesRegex(ValueError, 'Unassigned'):
            check(history=pending)
        queue['source_condition_version'] = 1
        self.assertEqual(check(history=item), [])
        with self.assertRaisesRegex(ValueError, 'version 2'):
            check(example=external)

    def test_frozen_case_coverage_uses_both_issues_for_one_receipt(self):
        ref = 'evidence/pair/issued.json'
        pair = dict(primary='a' * 64, fallback='b' * 64)
        pub = dict(status='PASS', publication_revision=4, **pair)
        record = dict(status='PASS', publication=pub)
        self.write('docs/' + ref, record)
        path = self.first[5:]
        cases = {'11': path, '12': path}
        row = dict(condition='resume', source_cases=cases, observed_on_revision=4,
                   observed_packages=pair, package_status='source_qualified_not_in_registered_pair')
        item = dict(state='source_verified_pending_integrated_release', installed=False,
                    level=2, evidence=path, issue=11)
        queue = dict(source_condition_version=1, registration=ref, registered_baseline=4,
                     conditional_deployment_blockers=[row], first=item, second=dict(item, issue=12),
                     example=dict(item, state='accepted_source_example', issue=13))
        self.write(evidence.GOALS, dict(execution_queue=queue))
        good = self.commit()
        expected = [dict(condition='resume', receipts=[self.first], source_cases=cases)]
        self.assertEqual(evidence.review(self.repo, good)['groups'], expected)
        self.write(self.first, dict(self.row, level=1))
        with self.assertRaisesRegex(ValueError, 'L2'):
            evidence.review(self.repo, self.commit())
        self.write(self.first, self.row)

        def validate(plan):
            return evidence.deployment_conditions(plan, record, lambda name: self.row)

        for bad in ({}, {'11': path}, {'11': path, '12': self.other[5:]},
                    dict(cases, **{'13': path}), [path]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate(dict(queue, conditional_deployment_blockers=[dict(row, source_cases=bad)]))
        for overrides in (dict(registered_baseline=3), dict(source_condition_version=True),
                          dict(source_condition_version=3), dict(second=item),
                          dict(first=dict(item, issue=True)), dict(first=dict(item, installed=True)),
                          dict(first=dict(item, level=1)), dict(first=dict(item, evidence='other')),
                          dict(conditional_deployment_blockers=[]),
                          dict(conditional_deployment_blockers=[row, row]),
                          dict(conditional_deployment_blockers=[
                              dict(row, source_cases={key: path}) for key in cases])):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                validate(dict(queue, **overrides))
        for change in (dict(observed_on_revision=5), dict(observed_packages=pair | {'primary': 'b'*64}),
                       dict(package_status='observed_on_installed_pair')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate(dict(queue, conditional_deployment_blockers=[dict(row, **change)]))
        del queue['source_condition_version']
        with self.assertRaisesRegex(ValueError, 'version'):
            validate(queue)
        pub['publication_revision'] = 6
        self.write('docs/' + ref, record)
        with self.assertRaisesRegex(ValueError, 'revision'):
            evidence.review(self.repo, self.commit())
        self.assertEqual(evidence.review(self.repo, good)['groups'], expected)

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

    def discover(self, tip, *, base=None, extras=()):
        return evidence.review(self.repo, tip, extras, since_commit=base or self.base,
                               discover_receipts=True)

    def test_automatic_review_is_opt_in_and_requires_a_frozen_base(self):
        self.write(self.other, self.row)
        tip = self.commit()
        with self.assertRaisesRegex(ValueError, 'since-commit'):
            evidence.review(self.repo, tip, discover_receipts=True)
        without = evidence.review(self.repo, tip, since_commit=self.base)
        self.assertEqual(set(without['receipts']), {self.first})
        self.assertNotIn('receipts', without['source_delta'])
        self.assertNotIn('source_inputs', evidence.impact(without))
        self.assertNotIn('ungrouped_l2_receipts', evidence.impact(without))
        same = self.discover(tip, base=tip)
        self.assertEqual(same['source_delta']['receipts'], dict(added=[], modified=[], removed=[]))
        self.assertEqual(set(same['receipts']), {self.first})
        self.assertEqual(evidence.impact(same)['ungrouped_l2_receipts'], [])

    def test_unassigned_l2_is_limited_to_changed_receipts_and_keeps_supplements(self):
        old = 'docs/evidence/old/change-validation.json'
        new = 'docs/evidence/new/registration/change-validation.json'
        local = 'docs/evidence/local/change-validation.json'
        self.write(old, self.row)
        self.write(self.other, self.row)
        base = self.commit()
        self.write(self.first, dict(self.row, scope='already in a group'))
        self.write(self.other, dict(self.row, scope='changed supplement'))
        self.write(new, self.row)
        self.write(local, dict(self.row, level=1))
        tip = self.commit()
        result = self.discover(tip, base=base, extras=[old, self.other])
        self.assertEqual(evidence.impact(result)['ungrouped_l2_receipts'], sorted([new, self.other]))
        self.assertEqual(result['groups'][0]['receipts'], [self.first])
        self.queue['additional'] = new[5:]
        self.plan()
        grouped = self.discover(self.commit(), base=base, extras=[old, self.other])
        self.assertEqual(evidence.impact(grouped)['ungrouped_l2_receipts'], [self.other])

    def test_finds_nested_receipts_independently_of_the_working_tree(self):
        nested = 'docs/evidence/new stage [2]/registration/change-validation.json'
        self.write(nested, self.row)
        self.write(self.other, self.row)
        self.write('docs/evidence/ignored/change-validation.json.bak', b'ignored')
        self.write('docs/log/stage/change-validation.json', b'ignored')
        tip = self.commit()
        self.write(nested, b'corrupt working copy')
        self.write('docs/evidence/local/change-validation.json', b'not committed')
        automatic = self.discover(tip, extras=[self.other])
        manual = evidence.review(self.repo, tip, [self.other, nested], since_commit=self.base)
        self.assertEqual(automatic['receipts'], manual['receipts'])
        self.assertEqual(automatic['source_delta']['receipts'],
                         dict(added=sorted([nested, self.other]), modified=[], removed=[]))
        self.assertEqual(automatic['groups'], manual['groups'])
        self.assertEqual(automatic['supplements'], [self.other])

    def test_reissued_moved_and_removed_receipts_never_replace_required_groups(self):
        self.write(self.other, self.row)
        base = self.commit()
        moved = 'docs/evidence/moved/change-validation.json'
        (self.repo/self.other).unlink()
        self.write(moved, self.row)
        self.write(self.first, dict(self.row, scope='new scope'))
        tip = self.commit()
        result = self.discover(tip, base=base)
        self.assertEqual(result['source_delta']['receipts'],
                         dict(added=[moved], modified=[self.first], removed=[self.other]))
        self.assertEqual(set(result['receipts']), {self.first, moved})
        self.assertEqual(result['groups'][0]['receipts'], [self.first])
        self.assertEqual(evidence.impact(result)['ungrouped_l2_receipts'], [moved])
        self.assertEqual(result['receipts'][self.first]['commit'], tip)
        with self.assertRaisesRegex(ValueError, 'Missing record'):
            self.discover(tip, base=base, extras=[self.other])
        (self.repo/self.first).unlink()
        with self.assertRaisesRegex(ValueError, 'Missing record'):
            self.discover(self.commit(), base=base)

    def test_discovery_keeps_intact_receipts_separate_from_file_references(self):
        same = 'tools/a.py'
        changed = 'tools/b.py'
        worker = 'src/server/worker.cpp'
        other = 'docs/evidence/three/change-validation.json'
        self.write(self.other, dict(self.row, inputs={same: self.write(same, b'A'),
                                                     worker: self.write(worker, b'C')}, level=1))
        self.write(other, dict(self.row, inputs={changed:self.write(changed, b'B'), self.name:self.pin}))
        self.commit()
        self.write(self.name, b'new dependency')
        report = self.discover(self.commit())
        self.assertEqual(evidence.impact(report)['source_inputs'], dict(
            unchanged_receipt=[same], reference_only=[changed],
            without_level_reference=sorted([self.name, worker])))
        self.write(self.proof, b'replaced')
        result = self.discover(self.commit())
        self.assertEqual(evidence.impact(result)['source_inputs']['without_level_reference'],
                         sorted([same, changed, self.name, worker]))

    def test_unlisted_bad_receipts_are_refused_without_executing_code(self):
        for receipt in (None, {}, dict(self.row, level=True), dict(self.row, artifacts=[])):
            self.write(self.other, receipt)
            with self.subTest(receipt=receipt), self.assertRaisesRegex(ValueError, 'Malformed evidence'):
                self.discover(self.commit())
        self.write(self.other, dict(self.row, inputs={self.name:'0' * 64}))
        with self.assertRaisesRegex(ValueError, 'Original input'):
            self.discover(self.commit())
        path = self.repo/self.other
        path.unlink()
        path.symlink_to('../one/change-validation.json')
        with self.assertRaisesRegex(ValueError, 'regular file'):
            self.discover(self.commit())

    def test_tree_delta_discovers_unrecorded_additions_and_schema_changes(self):
        worker = 'src/service/new_worker.h'
        schema = 'docs/new.schema.json'
        wanted = self.write(worker, b'new')
        self.write(schema, {})
        self.write('docs/log/history.md', b'log')
        self.write('README.md', b'notes')
        self.write(self.other, dict(self.row, inputs={worker: wanted}, level=1))
        tip = self.commit()
        self.write(worker, b'uncommitted')
        old = evidence.review(self.repo, tip)
        self.assertNotIn('source_delta', old)
        self.assertEqual(old['current_input_references'], {})
        report = evidence.review(self.repo, tip, [self.other], since_commit=self.base)
        delta = report['source_delta']
        self.assertEqual(delta['base_commit'], self.base)
        self.assertEqual(delta['documentation'], ['README.md'])
        self.assertEqual(set(delta['inputs']), {schema, worker})
        self.assertEqual(delta['inputs'][worker], dict(
            before=None, after=dict(mode='100644', sha256=wanted), level=2,
            references_at_level=[], unchanged_at_level=[]))
        self.assertEqual(delta['inputs'][schema]['references_at_level'], [])
        self.write(worker, b'new')
        self.write(self.other, dict(self.row, inputs={worker: wanted}))
        report = evidence.review(self.repo, self.commit(), [self.other], since_commit=self.base)
        self.assertEqual(report['source_delta']['inputs'][worker]['unchanged_at_level'], [self.other])

    def test_move_covers_both_names_and_requires_a_deletion_record(self):
        target = 'tools/new [path].py'
        (self.repo / self.name).rename(self.repo / target)
        self.write(self.other, dict(self.row, inputs={target: self.pin}))
        first = evidence.review(self.repo, self.commit(), [self.other], since_commit=self.base)
        files = first['source_delta']['inputs']
        self.assertEqual(set(files), {self.name, target})
        self.assertEqual(files[self.name]['before'], files[target]['after'])
        self.assertIsNone(files[self.name]['after'])
        self.assertEqual(files[self.name]['references_at_level'], [])
        self.assertEqual(files[target]['unchanged_at_level'], [self.other])
        self.write(self.other, dict(self.row, inputs={target: self.pin, self.name: 'deleted'}))
        next_report = evidence.review(self.repo, self.commit(), [self.other], since_commit=self.base)
        self.assertEqual(next_report['source_delta']['inputs'][self.name]['unchanged_at_level'],
                         [self.other])

    def test_new_input_with_changed_dependency_or_replaced_result(self):
        new = 'tests/fixtures/new.json'
        pins = {new: self.write(new, {}), self.name: self.pin}
        self.write(self.other, dict(self.row, inputs=pins))
        self.commit()
        self.write(self.name, b'changed')
        first = evidence.review(self.repo, self.commit(), [self.other], since_commit=self.base)
        entry = first['source_delta']['inputs'][new]
        self.assertEqual(entry['references_at_level'], [self.other])
        self.assertEqual(entry['unchanged_at_level'], [])
        self.write(self.proof, b'replaced proof')
        last = evidence.review(self.repo, self.commit(), [self.other], since_commit=self.base)
        self.assertEqual(last['source_delta']['inputs'][new]['references_at_level'], [])

    def test_delta_requires_exact_ancestor_and_regular_files(self):
        self.write('tools/next', b'new')
        future = self.commit()
        for base in ('HEAD', future):
            with self.subTest(base=base), self.assertRaises(ValueError):
                evidence.review(self.repo, self.base, since_commit=base)
        same = evidence.review(self.repo, future, since_commit=future)
        self.assertEqual(same['source_delta']['inputs'], {})
        (self.repo / 'tools/link').symlink_to('next')
        with self.assertRaisesRegex(ValueError, 'regular file'):
            evidence.review(self.repo, self.commit(), since_commit=self.base)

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
        impact = evidence.impact(result)
        self.assertEqual(impact['unchanged_receipts'], [self.other])
        self.assertEqual(impact['changed_input_receipts'], [self.first])
        self.assertEqual(impact['groups'][0]['outside_group_only'], [self.name])
        self.assertEqual(impact['groups'][0]['unchanged_receipts'], [])
        self.assertEqual(impact['inputs'][self.name]['unchanged_at_level'], [self.other])

    def test_execute_permission_is_part_of_input_and_result_identity(self):
        self.git('config', 'core.filemode', 'true')
        for name in (self.name, self.proof):
            (self.repo / name).chmod(0o755)
        tip = self.commit()
        for name in (self.name, self.proof):
            self.assertEqual(self.git('rev-parse', self.base+':'+name),
                             self.git('rev-parse', tip+':'+name))
        result = evidence.review(self.repo, tip, since_commit=self.base)
        change = result['source_delta']['inputs'][self.name]
        self.assertEqual(change['before'], dict(mode='100644', sha256=self.pin))
        self.assertEqual(change['after'], dict(mode='100755', sha256=self.pin))
        self.assertEqual(change['references_at_level'], [])
        self.assertEqual(result['current_input_references'], {self.name: []})
        impact = evidence.impact(result)
        self.assertEqual(impact['unchanged_receipts'], [])
        self.assertEqual(impact['changed_artifact_receipts'], [self.first])
        self.assertEqual(impact['groups'][0]['changed_artifacts'], [self.proof])
        self.assertEqual(impact['groups'][0]['changed_inputs'], [self.name])
        for name in (self.name, self.proof):
            (self.repo / name).chmod(0o644)
        restored = evidence.impact(evidence.review(self.repo, self.commit()))
        self.assertEqual(restored['unchanged_receipts'], [self.first])
        self.assertFalse(restored['inputs'])

    def test_level_one_pointer_cannot_cover_a_critical_input(self):
        key = 'src/server/request.cpp'
        self.row['inputs'][key] = self.write(key, b'first')
        self.write(self.first, self.row)
        self.commit()
        new = self.write(key, b'second')
        self.write(self.other, dict(self.row, inputs={key: new}, level=1))
        result = evidence.review(self.repo, self.commit(), [self.other])
        self.assertEqual(result['current_input_references'][key], [self.other])
        impact = evidence.impact(result)
        self.assertEqual(impact['inputs'][key], dict(
            level=2, references_at_level=[], unchanged_at_level=[]))
        self.assertEqual(impact['groups'][0]['without_level_reference'], [key])
        self.assertEqual(impact['groups'][0]['outside_group_only'], [])

    def test_queue_pins_shared_checks_without_changing_the_groups(self):
        new = self.write(self.name, b'new')
        self.write(self.other, dict(self.row, inputs={self.name: new}))
        release = dict(evidence_supplements=[self.other])
        self.write(evidence.GOALS, dict(execution_queue=dict(
            conditional_deployment_blockers=[self.queue], next_integrated_release=release)))
        head = self.commit()
        self.plan()  # Uncommitted changes cannot remove the shared check.
        result = evidence.review(self.repo, head)
        self.assertEqual(result, evidence.review(self.repo, head, [self.other]))
        self.assertEqual(result['supplements'], [self.other])
        self.assertEqual(result['groups'][0]['receipts'], [self.first])
        self.assertEqual(result['current_input_references'][self.name], [self.other])
        self.assertEqual(evidence.review(self.repo, self.base)['supplements'], [])

    def test_invalid_shared_checks_are_not_silently_skipped(self):
        for bad in (None, self.other, [False], ['tools/ci/change-validation.json'],
                    ['docs/evidence/../change-validation.json']):
            with self.subTest(bad=bad):
                self.write(evidence.GOALS, dict(execution_queue=dict(
                    conditional_deployment_blockers=[self.queue],
                    next_integrated_release=dict(evidence_supplements=bad))))
                head = self.commit()
                with self.assertRaises(ValueError):
                    evidence.review(self.repo, head)

    def test_matching_reference_can_have_other_changed_dependencies(self):
        new = self.write(self.name, b'new')
        dependency = 'tools/dependency.py'
        pins = {self.name: new, dependency: self.write(dependency, b'old')}
        self.write(self.other, dict(self.row, inputs=pins))
        self.queue['new'] = self.other[5:]
        self.plan()
        self.commit()
        self.write(dependency, b'changed')
        result = evidence.impact(evidence.review(self.repo, self.commit()))
        self.assertEqual(result['unchanged_receipts'], [])
        self.assertEqual(result['inputs'][self.name]['references_at_level'], [self.other])
        self.assertEqual(result['inputs'][self.name]['unchanged_at_level'], [])
        self.assertEqual(result['groups'][0]['without_level_reference'], [dependency])
        self.assertEqual(result['groups'][0]['outside_group_only'], [])

    def test_only_an_explicit_removal_can_reference_a_deleted_input(self):
        (self.repo / self.name).unlink()
        self.write(self.other, dict(self.row, inputs={self.name: 'deleted'}))
        head = self.commit()
        missing = evidence.review(self.repo, head)
        self.assertEqual(missing['current_input_references'][self.name], [])
        impact = evidence.impact(evidence.review(self.repo, head, [self.other]))
        self.assertEqual(impact['inputs'][self.name]['unchanged_at_level'], [self.other])
        self.write(self.name, b'restored')
        impact = evidence.impact(evidence.review(self.repo, self.commit(), [self.other]))
        self.assertEqual(impact['inputs'][self.name]['references_at_level'], [])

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
