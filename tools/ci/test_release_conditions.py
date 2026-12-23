import copy
import gzip
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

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
        self.sources = dict(source_receipts=self.pins)
        self.issued['inherited_sdk_and_host_sources'] = sha(json.dumps(self.sources))
        self.plan = None

    def check(self, *, issued=False, pin=None):
        for name, obj in (('conditions', self.proofs), ('packages', self.packages),
                          ('source-reuse', self.sources)):
            (self.root / (name + '.json')).write_text(json.dumps(obj))
        if self.plan is not None:
            (self.root / 'distribution-plan.json').write_text(json.dumps(self.plan))
        return audit.match(self.queue, self.prior, self.root,
                           issued=self.issued if issued else None, root=self.root, file_handoff_sha256=pin)

    def file_case(self):
        """Attach a real rehearsal to otherwise synthetic release metadata."""
        from tools.serve_audit.test_file_receipt_handoff import synthetic_bindings
        stage = 'evidence/serve-file-cancel-handoff-20261223'
        receipt = stage + '/change-validation.json'
        root = Path(__file__).resolve().parents[2]
        path = self.root/'docs'/receipt
        path.parent.mkdir(parents=True)
        path.write_bytes((root/'docs'/receipt).read_bytes())
        self.pins['docs/'+receipt] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.queue[0]['pair_handoff_rehearsal'] = receipt
        self.proofs[1]['receipts'].append('docs/'+receipt)
        self.issued['inherited_sdk_and_host_sources'] = sha(json.dumps(self.sources))
        records = json.loads(gzip.decompress((root/'docs'/stage/'observations.json.gz').read_bytes()))
        _, executions, wires = synthetic_bindings(records['stages'])
        for boot in executions:
            package = self.packages[boot['role']]
            package['ingress_sha256'] = boot['ingress']
            boot.update(manifest=package['manifest_sha256'], engine=package['binary'], protocol=package['protocol'])
        self.issued['qualification']['packages_sha256'] = sha(json.dumps(self.packages))
        return executions, wires

    def test_missing_file_proof_blocks_issuance_even_if_all_source_pins_match(self):
        self.file_case()
        with self.assertRaisesRegex(ValueError, 'handoff'):
            self.check(issued=True)

    def save_file_case(self, runs, wires):
        raw = audit.encode_file_handoff(self.packages, runs, wires)
        (self.root/audit.FILE_RECORD).write_bytes(raw)
        pin = hashlib.sha256(raw).hexdigest()
        self.issued['qualification']['file_handoff_sha256'] = pin
        return pin

    def test_early_file_check_has_no_false_success_and_uses_a_separate_pin(self):
        runs, wires = self.file_case()
        self.assertEqual(self.check()['file_handoff'], {'status':'pending'})
        runs[0]['business']['other'] = 'not part of file verification'
        runs[0]['business']['file_receipts']['diagnostics'] = 'not part of file verification'
        pin = self.save_file_case(runs, wires)
        self.assertNotIn(b'not part of file verification', (self.root/audit.FILE_RECORD).read_bytes())
        self.assertEqual(self.check()['file_handoff'], {'status':'pending'})
        wanted = dict(status='verified', sha256=pin, format='q4t-file-handoff-v2', requests=[6,21,19])
        self.assertEqual(self.check(pin=pin)['file_handoff'], wanted)
        self.assertEqual(self.check(issued=True)['file_handoff'], wanted)
        with self.assertRaisesRegex(ValueError, 'inconsistent'):
            self.check(issued=True, pin='f'*64)
        del self.issued['qualification']['file_handoff_sha256']
        with self.assertRaisesRegex(ValueError, 'issued file handoff'):
            self.check(issued=True, pin=pin)

    def test_explicit_null_receipt_never_selects_preliminary_mode(self):
        pin = self.save_file_case(*self.file_case())
        self.assertEqual(self.check(pin=pin)['file_handoff']['status'], 'verified')
        previous, queue, issued = (self.root/name for name in ('previous', 'queue', 'issued'))
        previous.write_text(json.dumps(self.prior))
        queue.write_text(json.dumps(self.queue))
        issued.write_text('null')
        cmd = ['release_conditions', '--previous', str(previous), '--conditions', str(queue),
               '--registration', str(self.root), '--issued', str(issued)]
        for extra in ([], ['--file-handoff-sha256', pin]):
            with self.subTest(extra=extra), patch.object(sys, 'argv', cmd + extra):
                with patch.object(sys, 'stderr', new_callable=io.StringIO) as error:
                    with self.assertRaises(SystemExit) as stop:
                        audit.main()
                self.assertEqual(stop.exception.code, 2)
                self.assertIn('Expected an issued receipt object', error.getvalue())

    def test_handoff_requires_exact_run_order_roles_and_capabilities_after_repin(self):
        runs, wires = self.file_case()
        pin = self.save_file_case(runs, wires)
        path = self.root/audit.FILE_RECORD
        original = json.loads(path.read_bytes())
        for edit in ('legacy', 'order', 'wrong_manifest', 'capability', 'prior', 'tenant', 'query',
                     'cancelled', 'read', 'unclean', 'missing_call', 'bad_wire', 'unexpected'):
            value = copy.deepcopy(original)
            boots = value['executions']
            actions = boots[1]['business']['file_receipts']['requests']
            if edit == 'legacy':
                del boots[1]['business']['file_receipts']['format']
            if edit == 'order':
                boots.reverse()
            if edit == 'wrong_manifest':
                boots[1]['manifest'] = boots[0]['manifest']
            if edit == 'capability':
                value['capabilities_base64'][0] = 'e30='
            if edit == 'prior':
                boots[1]['engine'] = self.old['engine']
            if edit == 'tenant':
                actions[17]['request']['tenant'] = 'alpha'
            if edit == 'query':
                actions[15]['request']['path'] = '/v1/uploads'
            if edit == 'cancelled':
                actions[15]['body'] = boots[0]['business']['file_receipts']['requests'][3]['body']
            if edit == 'read':
                actions[-1]['body'] = ''
            if edit == 'unclean':
                boots[2]['ports_free'] = False
            if edit == 'missing_call':
                actions.pop(16)
            if edit == 'bad_wire':
                value['capabilities_base64'][2] += '?'
            if edit == 'unexpected':
                boots[1]['business']['other'] = {}
            path.write_text(json.dumps(value))
            with self.subTest(edit=edit), self.assertRaisesRegex(ValueError, 'digest'):
                self.check(pin=pin)
            self.issued['qualification']['file_handoff_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.check(issued=True)

    def test_handoff_cannot_be_downgraded_to_a_source_only_condition(self):
        runs, wires = self.file_case()
        self.save_file_case(runs, wires)
        field = self.queue[0].pop('pair_handoff_rehearsal')
        self.queue[0]['nested'].append(field)
        with self.assertRaisesRegex(ValueError, 'handoff condition'):
            self.check(issued=True)
        self.queue[0]['nested'].remove(field)
        self.proofs[1]['receipts'].remove('docs/'+field)
        with self.assertRaisesRegex(ValueError, 'handoff condition'):
            self.check(issued=True)

    def test_unrelated_release_must_not_claim_a_file_handoff(self):
        with self.assertRaisesRegex(ValueError, 'Unexpected file handoff'):
            self.check(pin='a'*64)
        self.issued['qualification']['file_handoff_sha256'] = 'b'*64
        with self.assertRaisesRegex(ValueError, 'Unexpected file handoff'):
            self.check(issued=True)

    def test_missing_aliased_oversize_and_ambiguous_handoff(self):
        runs, wires = self.file_case()
        self.save_file_case(runs, wires)
        location = self.root/audit.FILE_RECORD
        path = self.root/'moved.json'
        location.rename(path)
        with self.assertRaises(OSError):
            self.check(issued=True)
        location.symlink_to(path)
        with self.assertRaises(OSError):
            self.check(issued=True)
        location.unlink()
        location.write_bytes(b'{"format":"ignored",' + path.read_bytes()[1:])
        self.issued['qualification']['file_handoff_sha256'] = hashlib.sha256(location.read_bytes()).hexdigest()
        with self.assertRaisesRegex(RuntimeError, 'duplicate metadata key'):
            self.check(issued=True)
        with location.open('wb') as output:
            output.truncate(audit.FILE_LIMIT + 1)
        with self.assertRaisesRegex(ValueError, 'size_limit'):
            self.check(issued=True)

    def scope_files(self):
        client = 'tools/sdk.py'
        service = 'tools/host.py'
        self.sources.update(client_sources={client: sha('reader')},
                            service_sources={service: sha('host')})
        self.proofs[0].update(clients=[client], service=[service])
        self.proofs[1].update(clients=[client], service=[])
        self.plan = dict(format='q4t-incremental-distribution-v2', publication_revision=8, roles={})
        for role, package in self.packages.items():
            package.update(client_files={client: sha('reader'), 'tools/other.py': sha('unchanged')},
                           service_sources={service: sha('host')})
            files = {'engine/clients/' + client: sha('reader'),
                     'engine/clients/tools/other.py': sha('unchanged'),
                     'source/' + service: sha('host')}
            self.plan['roles'][role] = dict(manifest=package['parent'], files=files,
                                           changes={'source/' + service: sha('old host')})

    def split_distribution(self):
        self.scope_files()
        self.plan.update(format='q4t-incremental-distribution-v3', source_commit='a' * 40,
                         client_commit='b' * 40, require_live_workers=False)
        for row in self.packages.values():
            row.update(manager=self.plan['source_commit'], client_source=self.plan['client_commit'])

    def fresh_distribution(self):
        self.split_distribution()
        self.plan['format'] = audit.FRESH_DISTRIBUTION
        for row in self.plan['roles'].values():
            row['client_selection'] = dict(compaction=False, programmatic_tools=True, stream=False,
                                           chat_stream=False, chat_usage=False, evals=False)
            row['previous_clients'] = {'engine/clients/tools/other.py': sha('unchanged')}
            row['changes']['engine/clients/tools/sdk.py'] = None
        self.sources['distribution_plan_sha256'] = sha(json.dumps(self.plan))
        self.issued['qualification']['packages_sha256'] = sha(json.dumps(self.packages))
        self.issued['inherited_sdk_and_host_sources'] = sha(json.dumps(self.sources))

    def test_fresh_issuance_binds_the_previous_inventory_and_its_changes(self):
        self.fresh_distribution()
        self.assertEqual(self.check(issued=True)['issued_revision'], 10)
        pin = self.sources.pop('distribution_plan_sha256')
        with self.assertRaisesRegex(ValueError, 'does not bind the distribution plan'):
            self.check()
        self.sources['distribution_plan_sha256'] = pin
        key = 'engine/clients/tools/sdk.py'
        for row in self.plan['roles'].values():
            row['previous_clients'][key] = row['files'][key]
            del row['changes'][key]
        with self.assertRaisesRegex(ValueError, 'does not bind the distribution plan'):
            self.check(issued=True)
        self.sources['distribution_plan_sha256'] = sha(json.dumps(self.plan))
        with self.assertRaisesRegex(ValueError, 'Publication does not bind'):
            self.check(issued=True)

    def test_fresh_distribution_requires_proof_for_previously_absent_clients(self):
        self.fresh_distribution()
        self.assertEqual(self.check()['source_receipts'], self.pins)
        self.sources['client_sources'].clear()
        for proof in self.proofs:
            proof['clients'] = []
        with self.assertRaisesRegex(ValueError, 'Unrecorded primary client_files change'):
            self.check()

    def test_fresh_distribution_does_not_allow_silent_additions_or_inventory_downgrade(self):
        self.fresh_distribution()
        key = 'engine/clients/tools/sdk.py'
        for role, row in self.plan['roles'].items():
            with self.subTest(role=role):
                del row['changes'][key]
                with self.assertRaisesRegex(ValueError, 'Incomplete client inventory'):
                    self.check()
                row['changes'][key] = None
                row['previous_clients'][key] = sha('old')
                with self.assertRaisesRegex(ValueError, 'Incomplete client inventory'):
                    self.check()
                del row['previous_clients'][key]
                del self.packages[role]['client_files']['tools/sdk.py']
                with self.assertRaisesRegex(ValueError, 'Incomplete client distribution'):
                    self.check()
                self.packages[role]['client_files']['tools/sdk.py'] = sha('reader')
        self.plan['format'] = 'q4t-incremental-distribution-v3'
        with self.assertRaisesRegex(ValueError, 'client inventory version'):
            self.check()

    def test_split_source_verifies_each_origin_on_both_packages(self):
        self.split_distribution()
        self.check()
        for role, row in self.packages.items():
            for key in ('client_source', 'manager'):
                with self.subTest(role=role, field=key):
                    pin = row[key]
                    row[key] = 'f' * 40
                    with self.assertRaisesRegex(ValueError, 'differs from distribution'):
                        self.check()
                    row[key] = pin

    def test_split_source_checks_unchanged_client_files_too(self):
        self.split_distribution()
        self.packages['fallback']['client_files']['tools/other.py'] = sha('later')
        with self.assertRaisesRegex(ValueError, 'Incomplete client distribution'):
            self.check()

    def test_split_source_rejects_incomplete_or_downgraded_plan(self):
        self.split_distribution()
        for key, value in (('format', 'q4t-incremental-distribution-v2'), ('client_commit', 'HEAD'),
                           ('source_commit', None), ('require_live_workers', True),
                           ('require_live_workers', 0)):
            with self.subTest(field=key, value=value):
                old, self.plan[key] = self.plan[key], value
                with self.assertRaises(ValueError):
                    self.check()
                self.plan[key] = old

    def test_shared_unchanged_client_and_updated_service(self):
        self.scope_files()
        self.assertEqual(self.check()['source_receipts'], self.pins)

    def test_each_package_must_contain_the_scoped_files(self):
        self.scope_files()
        for role, row in self.packages.items():
            for field, name in (('client_files', 'tools/sdk.py'), ('service_sources', 'tools/host.py')):
                with self.subTest(role=role, field=field):
                    value = row[field].pop(name)
                    with self.assertRaisesRegex(ValueError, role + ' ' + field):
                        self.check()
                    row[field][name] = sha('stale')
                    with self.assertRaisesRegex(ValueError, role + ' ' + field):
                        self.check()
                    row[field][name] = value

    def test_agreement_between_packages_cannot_override_frozen_plan(self):
        self.scope_files()
        self.sources['client_sources']['tools/sdk.py'] = sha('old')
        for package in self.packages.values():
            package['client_files']['tools/sdk.py'] = sha('old')
        with self.assertRaisesRegex(ValueError, 'differs from distribution'):
            self.check()

    def test_invalid_hash_even_if_consistent(self):
        self.scope_files()
        self.sources['client_sources']['tools/sdk.py'] = 'short'
        for role, row in self.packages.items():
            row['client_files']['tools/sdk.py'] = 'short'
            self.plan['roles'][role]['files']['engine/clients/tools/sdk.py'] = 'short'
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            self.check()

    def test_no_partial_or_missing_scope(self):
        self.scope_files()
        self.proofs[0]['service'] = []
        with self.assertRaisesRegex(ValueError, 'exact service_sources'):
            self.check()
        del self.sources['service_sources']
        with self.assertRaisesRegex(ValueError, 'Unrecorded'):
            self.check()
        self.proofs[0]['service'] = ['tools/host.py']
        with self.assertRaisesRegex(ValueError, 'exact service_sources'):
            self.check()

    def test_invalid_member_claims(self):
        self.scope_files()
        for names in (None, 'file', [False], ['tools/sdk.py'] * 2, ['../x'], ['tools//x'],
                      ['.'], ['/x'], ['tools/x\0y'], ['tools/extra.py'], ['tools/host.py']):
            with self.subTest(names=names):
                self.proofs[0]['clients'] = names
                with self.assertRaises(ValueError):
                    self.check()

    def test_missing_or_foreign_distribution(self):
        self.scope_files()
        plan, self.plan = self.plan, None
        with self.assertRaisesRegex(ValueError, 'Missing distribution'):
            self.check()
        self.plan = dict(plan, publication_revision=6)
        with self.assertRaisesRegex(ValueError, 'another package pair'):
            self.check()
        self.plan = plan
        self.plan['roles']['fallback']['manifest'] = self.old['primary']
        with self.assertRaisesRegex(ValueError, 'another package pair'):
            self.check()

    def test_bad_scope_type(self):
        self.scope_files()
        self.sources['service_sources'] = []
        with self.assertRaisesRegex(ValueError, 'Invalid service_sources'):
            self.check()

    def test_distribution_changes_are_a_mapping(self):
        self.scope_files()
        self.plan['roles']['fallback']['changes'] = []
        with self.assertRaisesRegex(ValueError, 'distribution file records'):
            self.check()

    def test_no_disguised_receipt_only_records(self):
        self.proofs[0]['service'] = ['tools/host.py']
        with self.assertRaisesRegex(ValueError, 'Missing distribution'):
            self.check()

    def test_order_labels_and_shared_evidence(self):
        report = self.check()
        self.assertEqual([g['key'] for g in report['groups']], ['stream', 'tools'])
        self.assertEqual(report['source_receipts'], self.pins)
        self.assertIsNone(report['issued_revision'])
        self.assertEqual(self.check(issued=True)['issued_revision'], 10)

    def test_grouped_cases_must_agree_before_matching_both_package_proofs(self):
        row = self.queue[0]
        path = row.pop('source_qualified')
        item = dict(state='source_verified_pending_integrated_release', installed=False,
                    level=2, evidence=path)
        for group in self.queue:
            group['package_status'] = 'source_qualified_not_in_registered_pair'
        row['source_cases'] = {'1': path, '2': path}
        queue = dict(registered_baseline=8, source_condition_version=1,
                     conditional_deployment_blockers=self.queue,
                     stream=dict(item, issue=1), restart=dict(item, issue=2))
        queue['registration'] = 'evidence/stream/issued.json'
        (self.root / 'docs' / queue['registration']).write_text(json.dumps(self.prior))

        def active():
            (self.root / audit.GOALS).write_text(json.dumps(dict(execution_queue=queue)))
            return audit.active_conditions(self.root, self.prior)

        receipt = self.root / 'docs' / path
        receipt.write_text('{"level":1}')
        with self.assertRaisesRegex(ValueError, 'L2'):
            active()
        receipt.write_text('{"level":2}')
        self.pins['docs/' + path] = sha(receipt.read_text())
        self.issued['inherited_sdk_and_host_sources'] = sha(json.dumps(self.sources))
        self.assertEqual(active(), self.queue)
        queue['source_condition_version'] = 2
        queue['prompt'] = dict(level=2, installed=False, issue=3, evidence='evidence/test/README.md')
        with self.assertRaisesRegex(ValueError, 'L2 delivery channel: 3'):
            active()
        del queue['prompt']
        self.assertEqual(active(), self.queue)
        report = self.check(issued=True)
        self.assertEqual(report['issued_revision'], 10)
        self.assertEqual(report['groups'][0]['source_cases'], row['source_cases'])
        del row['source_cases']['1']
        with self.assertRaisesRegex(ValueError, 'Unassigned'):
            active()
        row['source_cases']['1'] = path
        row['package_status'] = 'requires_package_review'
        row['observed_on_revision'] = 7
        self.assertEqual(active(), self.queue)
        with self.assertRaisesRegex(ValueError, 'another package pair'):
            self.check()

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
