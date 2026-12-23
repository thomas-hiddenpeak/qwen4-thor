"""Real registration files/locks; all model and service receipts are CPU fakes."""
import copy
import json
import os
from pathlib import Path
import shutil
import unittest
import uuid
from unittest import mock

from tools.serve_recovery import access_store, bundle, deployment, ledger, store
from tools.serve_recovery import test_profile_deployment, version_contract as contract
from tools.serve_recovery import version_policy, version_registration as manager, version_store


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.base = test_profile_deployment.DeploymentTests()
        self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.base.switch()
        self.state = self.base.state
        self.binding = self.base.binding
        self.root = dict(package=str(self.base.new),manifest_sha256=self.base.new_sha)
        self.fallback = dict(package=str(self.base.old),manifest_sha256=self.base.old_sha)
        old = contract.payload(self.fallback)
        self.decision = self.base.fixture.directory/'cpu-acceptance.json'
        self.release = self.base.fixture.directory/'cpu-service-release.json'
        bundle.engine.save(self.decision,dict(status='PASS_CPU_FIXTURE',acceptance='ACCEPT_CPU_FIXTURE',
            manifest_sha256=self.base.old_sha,engine_binary_sha256=old['binding']['binary_sha256'],
            actual_business=dict(status='PASS_CPU_FIXTURE',env_abort=False,
                postflight={k:True for k in ('sources_unchanged','owned_processes_gone',
                                            'ports_free','lock_released')})))
        bundle.engine.save(self.release,dict(acceptance='ACCEPT_CPU_FIXTURE',recovery_accepted=True,
            package=str(self.base.old),manifest_sha256=self.base.old_sha,
            engine_binary_sha256=old['binding']['binary_sha256'],
            acceptance_sha256=bundle.engine.sha(self.decision)))
        self.receipt = self.receipts()
        self.registration = self.prepare()
        self.core_before = (self.state/'ledger.json').read_bytes()

    def receipts(self):
        return {name:dict(path=str(path),sha256=bundle.engine.sha(path))
                for name,path in [('release',self.release),('decision',self.decision)]}

    def prepare(self, root=None):
        root = self.root if root is None else root
        return contract.prepare(root,root,self.fallback,str(uuid.uuid4()),
                                fallback_acceptance=self.receipt)

    def install(self, registration=None, expected=None):
        registration = self.registration if registration is None else registration
        return manager.install(self.state,registration,
            request_id=registration['registry']['cycle_id'],expected_cycle=expected)

    def load(self):
        return version_store.execute(self.binding,dict(sequence=1,op='load'))

    def consume(self):
        value = self.load();payload = value['registry']['payloads']['primary']
        event = dict(role='model',generation=1,boot_id=value['boot_id'],
            payload_sha256=payload['manifest_sha256'],kind='native_process_signal',
            signal=11,fingerprint='e'*64)
        proof = dict(desired='RUNNING',boot_id=value['boot_id'],
            payload_sha256=payload['manifest_sha256'],generations={r:1 for r in version_policy.ROLES},
            termination_requested=False,**{k:True for k in version_policy.GUARDS})
        candidate = version_policy.observe(value,event,proof,str(uuid.uuid4()))
        return version_store.execute(self.binding,dict(sequence=2,op='commit',
            request_id=str(uuid.uuid4()),expected_revision=value['revision'],candidate=candidate))

    def repack_old_build_receipt(self):
        directory = self.base.fixture.directory/'same-programs'
        shutil.copytree(self.base.old, directory)
        native = directory/'native-build.json'
        before = native.read_bytes()
        data = json.loads(before)
        native.chmod(0o600)
        native.write_bytes(json.dumps(data, indent=4, sort_keys=True).encode() + b'\n')
        native.chmod(0o400)
        self.assertNotEqual(before, native.read_bytes())
        manifest_path = directory/'manifest.json'
        manifest = bundle.engine.read(manifest_path)
        manifest['files']['native-build.json'] = bundle.engine.sha(native)
        bundle.engine.save(manifest_path, manifest)
        digest = bundle.engine.sha(manifest_path)
        launcher = directory/'bin/q4t'
        launcher.chmod(0o700)
        launcher.write_bytes(bundle.launcher(digest, manifest['python']['path']))
        launcher.chmod(0o500)
        return dict(package=str(directory), manifest_sha256=digest)

    def test_new_cycle_rejects_metadata_only_repack_before_state_creation(self):
        alias = self.repack_old_build_receipt()
        self.assertNotEqual(alias['manifest_sha256'], self.fallback['manifest_sha256'])
        cycle = str(uuid.uuid4())
        with self.assertRaisesRegex(ledger.LedgerError, 'different executable or service code'):
            contract.prepare(self.root, alias, self.fallback, cycle,
                             fallback_acceptance=self.receipt)
        historical = contract.qualify(self.root, alias, self.fallback, cycle,
                                      fallback_acceptance=self.receipt).registration
        self.assertEqual(contract.verify(historical), historical)
        with self.assertRaisesRegex(ledger.LedgerError, 'different executable or service code'):
            self.install(historical)
        self.assertFalse(manager.present(self.state))
        self.assertEqual((self.state/'ledger.json').read_bytes(), self.core_before)

    def test_existing_repacked_cycle_can_resume_and_be_replaced(self):
        alias = self.repack_old_build_receipt()
        cycle = str(uuid.uuid4())
        historical = contract.qualify(self.root, alias, self.fallback, cycle,
                                      fallback_acceptance=self.receipt).registration
        with mock.patch.object(contract, 'require_distinct_programs'):
            self.install(historical)
        self.install(historical)
        self.assertEqual(self.load()['registry']['cycle_id'], cycle)
        self.install(self.registration, expected=cycle)
        self.assertEqual(self.load()['registry']['cycle_id'], self.registration['registry']['cycle_id'])

    def test_gateway_or_controller_only_change_is_a_distinct_program(self):
        qualified = contract.verified_qualification(self.registration)
        duplicate = qualified._replace(primary=copy.deepcopy(qualified.fallback))
        with self.assertRaises(ledger.LedgerError):
            contract.require_distinct_programs(duplicate)
        for kind in ('gateway', 'controller'):
            with self.subTest(kind=kind):
                changed = duplicate._replace(primary=copy.deepcopy(duplicate.primary))
                if kind == 'gateway':
                    changed.primary['binding']['ingress_sha256'] = '0'*64
                else:
                    path = 'source/tools/serve_recovery/controller.py'
                    changed.primary['manifest']['files'][path] = '0'*64
                contract.require_distinct_programs(changed)

    def test_interrupted_legacy_repack_keeps_exact_intent_retry(self):
        alias = self.repack_old_build_receipt()
        cycle = str(uuid.uuid4())
        historical = contract.qualify(self.root, alias, self.fallback, cycle,
                                      fallback_acceptance=self.receipt).registration
        original_write = store.Store.write_all
        def interrupt_intent(fd, raw):
            if b'q4t-version-registration-intent-v1' in raw:
                os.write(fd, raw[:127])
                raise OSError('interrupted legacy intent')
            original_write(fd, raw)
        with mock.patch.object(contract, 'require_distinct_programs'), \
                mock.patch.object(store.Store, 'write_all', side_effect=interrupt_intent), \
                self.assertRaisesRegex(OSError, 'interrupted legacy intent'):
            self.install(historical)
        temporary = self.state/manager.DIRECTORY/(cycle+'.json.new')
        self.assertEqual(temporary.stat().st_size, 127)
        self.install(historical)
        self.assertFalse(temporary.exists())
        self.assertEqual(self.load()['registry'], historical['registry'])

    def test_exact_qualification_registration_and_later_replay_keep_consumed_state(self):
        contract.verify(self.registration)
        self.install();spent = self.consume()
        replay = self.install()
        self.assertTrue(replay['fallback_consumed'])
        self.assertEqual(self.load(),spent)
        actual = manager.load(self.state,deployment.read_descriptor(self.state))
        self.assertEqual(actual['registration'],self.registration)
        self.assertEqual(actual['state'],spent)
        self.assertEqual((self.state/'ledger.json').read_bytes(),self.core_before)

    def content_qualified_fallback(self):
        from tools.serve_recovery import model_content
        engine = bundle.engine
        fixture = self.base.fixture
        self.install()
        path = fixture.model/'weights.safetensors'
        original = engine.read(self.base.old/'manifest.json')['model_assets']
        (self.base.old/'engine/q4t').write_bytes(b'cpu engine')
        path.chmod(path.stat().st_mode ^ 0o100)
        current = bundle.file_identity(path)
        revision = 'e'*40
        index, audit = (fixture.directory/n for n in ('index.json', 'audit.json'))
        digest = engine.sha(path)
        engine.save(index, dict(id='test/cpu', sha=revision, siblings=[
            dict(rfilename=path.name, size=current['size'],
                 lfs=dict(size=current['size'], sha256=digest))]))
        engine.save(audit, dict(status='PASS', revision=revision,
            retained_manifest_sha256=self.base.old_sha,
            previous_engine_sha256=engine.sha(self.base.old/'engine/q4t'),
            upstream_receipt_sha256=engine.sha(index), assets={path.name:dict(
                matched=True, sha256=digest, expected_sha256=digest,
                sealed=original[path.name], current=current)}))
        adapted = model_content.prepare(self.base.old, self.base.old_sha,
            audit, engine.sha(audit), engine.sha(index),
            model_content.source_index(index, engine.sha(index), 'test/cpu', revision),
            fixture.directory/'detached')
        self.fallback = {k:adapted[k] for k in ('package', 'manifest_sha256')}
        for key, file in (('upstream_index', index), ('content_report', audit)):
            self.receipt[key] = dict(path=str(file), sha256=engine.sha(file))
        return audit

    def test_recorded_content_adapter_is_bound_on_registration_and_replay(self):
        from tools.serve_recovery import model_content
        engine, fixture = bundle.engine, self.base.fixture
        audit = self.content_qualified_fallback()
        package, digest = self.base.prepare('fresh-primary')
        root = dict(package=str(package), manifest_sha256=digest)
        with mock.patch.object(self, 'receipt', self.receipts()):
            with self.assertRaisesRegex(ValueError, 'requires its audit report'):
                self.prepare(root)
        acceptance_file = fixture.directory/'audited-fallback-acceptance.json'
        engine.save(acceptance_file, self.receipt)
        frozen = (self.state/'version-selection/policy.json').read_bytes()
        history = model_content.audit_history(self.state, self.fallback, acceptance_file,
                                              engine.sha(acceptance_file))
        self.assertEqual(history['archived_manifests'],
                         sorted([self.base.old_sha, self.base.new_sha]))
        self.assertEqual(history['registrations'], 1)
        self.assertEqual((self.state/'version-selection/policy.json').read_bytes(), frozen)
        with self.assertRaisesRegex(ValueError, 'model asset identity changed'):
            contract.verify(self.registration)
        registration = self.prepare(root)
        contract.verify(registration)
        primary, fallback = map(contract.payload, (root, self.fallback))
        with self.assertRaisesRegex(ValueError, 'fixed model identity'):
            contract.compatible(primary, fallback)
        grant = contract.registered_compatibility(primary, fallback, registration)
        self.assertEqual(ledger.digest(grant), registration['registry']['compatibility_sha256'])

        altered = copy.deepcopy(fallback)
        altered['manifest']['files']['source/tools/serve_recovery/controller.py'] = '7'*64
        with self.assertRaisesRegex(ValueError, 'another package contract'):
            contract.accepted_fallback(self.receipt, altered)
        self.receipt['upstream_index']['sha256'] = 'f'*64
        with self.assertRaisesRegex(ValueError, 'model evidence differ'):
            self.prepare(root)
        audit.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'content report identity differs'):
            contract.verify(registration)

    def test_stopped_publication_replays_audited_history_and_rejects_stale_target(self):
        from tools.serve_recovery import publication, publication_files, service, test_publication
        engine, fixture = bundle.engine, self.base.fixture
        root = fixture.directory/'public'
        root.mkdir(mode=0o700)
        # The profile fixtures synthesize inner manifests. Supply the real
        # files that the publication generation must copy and verify.
        def materialize(package):
            dest = package/'engine'
            shutil.copyfile(fixture.binary, dest/'q4t')
            engine.save(dest/'q4t.release.json', dict(cpu_fixture=True))
            inner = engine.read(dest/'manifest.json')
            self.assertEqual(inner['files']['q4t'], engine.sha(dest/'q4t'))
            inner['files']['q4t.release.json'] = engine.sha(dest/'q4t.release.json')
            engine.save(dest/'manifest.json', inner)

        materialize(self.base.new)
        for name in ('q4t', 'q4t.release.json'):
            shutil.copyfile(self.base.new/'engine'/name, root/name)
        (root/'service').symlink_to(self.base.new)
        test_publication.accepted(self.base.new, self.base.new_sha, self.state,
                                  root/'service.release.json')
        audit = self.content_qualified_fallback()
        spent = self.consume()
        proof = dict(descriptor=self.fallback, acceptance=self.receipt)
        target, digest = self.base.prepare('fresh-publish')
        materialize(target)
        release = test_publication.accepted(target, digest, self.state, fixture.directory/'fresh.json')
        request = str(uuid.uuid4())
        args = dict(state=self.state, request_id=request, root=root, package=target,
                    digest=digest, release=release, expected=self.base.new_sha, revision=0)
        lease = fixture.directory/'private-cpu-lease'
        acquire_lease = service.acquire_lease
        with mock.patch.object(service, 'acquire_lease', side_effect=lambda _: acquire_lease(lease)):
            with self.assertRaisesRegex(ValueError, 'model asset identity changed'):
                publication.execute(**args)
            with self.assertRaisesRegex(ValueError, 'model asset identity changed'):
                publication.execute(**dict(args, package=self.base.new, digest=self.base.new_sha,
                    release=root/'service.release.json'), model_history=proof)
            self.assertFalse(publication.intent_path(self.state, request).exists())
            original_replace = publication_files.replace_link

            def fail_selection(path, destination):
                if path.name == 'current':
                    raise OSError('interrupted publication')
                original_replace(path, destination)
            with mock.patch.object(publication_files, 'replace_link', side_effect=fail_selection):
                with self.assertRaisesRegex(OSError, 'interrupted publication'):
                    publication.execute(**args, model_history=proof)
            saved = publication.load_intent(self.state, deployment.read_descriptor(self.state), request)
            self.assertEqual(saved['model_history'], proof)
            before = audit.read_bytes()
            audit.write_text('{}')
            with self.assertRaisesRegex(ValueError, 'content report identity differs'):
                publication.execute(self.state, request_id=request, resume=True)
            audit.write_bytes(before)
            with self.assertRaisesRegex(ValueError, 'model evidence conflict'):
                publication.execute(**args)
            done = publication.execute(self.state, request_id=request, resume=True)
            self.assertTrue(done['durable'])
            self.assertTrue(publication.execute(self.state, request_id=request, resume=True)['replayed'])
        self.assertEqual((root/'service').resolve(), target)
        self.assertTrue(publication.status(self.state)['ready'])
        self.assertEqual(self.load(), spent)
        self.assertEqual((self.state/'ledger.json').read_bytes(), self.core_before)
        with self.assertRaisesRegex(ValueError, 'model asset identity changed'):
            bundle.verify(self.base.new, self.base.new_sha)

    def test_resigned_failed_service_business_does_not_qualify_old_payload(self):
        decision = bundle.engine.read(self.decision)
        decision['actual_business']['env_abort'] = True
        bundle.engine.save(self.decision,decision)
        release = bundle.engine.read(self.release)
        release['acceptance_sha256'] = bundle.engine.sha(self.decision)
        bundle.engine.save(self.release,release)
        self.receipt = self.receipts()
        with self.assertRaisesRegex(ValueError,'real service business'):self.prepare()
        self.assertFalse(manager.present(self.state))

    def test_resigned_registration_or_changed_capacity_cannot_bypass_actual_contract(self):
        for field in ('compatibility_sha256','qualification_sha256','root_manifest_sha256'):
            bad = copy.deepcopy(self.registration);bad['registry'][field]='f'*64
            with self.assertRaises(ValueError):contract.verify(bad)
        package,digest = self.base.prepare('changed-capacity',max_tokens=512)
        root = dict(package=str(package),manifest_sha256=digest)
        with self.assertRaisesRegex(ValueError,'settings or capacity'):self.prepare(root)

    def test_partial_intent_recovers_frozen_seed_without_reading_a_new_boot(self):
        original = store.Store.write_all;fired = False
        def short(fd,raw):
            nonlocal fired
            if not fired and b'q4t-version-registration-intent-v1' in raw:
                fired=True;os.write(fd,raw[:73]);raise OSError('partial registration intent')
            return original(fd,raw)
        with mock.patch.object(store.Store,'write_all',side_effect=short),self.assertRaises(OSError):
            self.install()
        self.assertTrue(fired)
        with mock.patch.object(store,'stamp',side_effect=AssertionError('new registration boot')):
            self.install()
        self.assertEqual(self.load()['boot_id'],self.registration['bootstrap_boot_id'])
        self.assertEqual((self.state/'ledger.json').read_bytes(),self.core_before)

    def test_initial_family_marker_failure_resumes_original_unpublished_seed(self):
        original = os.replace
        def fail(src,dst,**kwargs):
            if Path(dst).name == 'version-selection.json':raise OSError('outer version marker')
            return original(src,dst,**kwargs)
        with mock.patch.object(os,'replace',side_effect=fail),self.assertRaises(OSError):self.install()
        before = (self.state/'version-selection/policy.json').read_bytes()
        with self.assertRaises(OSError):manager.load(self.state,deployment.read_descriptor(self.state))
        self.install()
        self.assertEqual(before,(self.state/'version-selection/policy.json').read_bytes())

    def test_same_deployment_cannot_rearm_a_consumed_cycle(self):
        self.install();spent = self.consume();next_registration = self.prepare()
        with self.assertRaisesRegex(ValueError,'changed repair deployment'):
            self.install(next_registration,spent['registry']['cycle_id'])
        self.assertEqual(self.load(),spent)

    def repair(self):
        self.base.fixture.binary.write_bytes(b'cpu explicit repair engine')
        self.base.fixture.base['files']['q4t'] = bundle.engine.sha(self.base.fixture.binary)
        self.base.fixture.base['protocol_sha256'] = 'f'*64
        package,digest = self.base.prepare('repaired-root')
        deployment.switch(self.state,package,digest,expected=self.root['manifest_sha256'],
                          request_id=str(uuid.uuid4()))
        return self.prepare(dict(package=str(package),manifest_sha256=digest))

    def test_full_history_preserves_legacy_slots_and_bounds_reserve(self):
        registration = self.registration
        self.install()
        original = None
        for count in range(2, 20):
            before = self.load()
            self.base.fixture.binary.write_bytes(f'cpu release {count}'.encode())
            self.base.fixture.base['files']['q4t'] = bundle.engine.sha(self.base.fixture.binary)
            package, digest = self.base.prepare('roll-'+str(count))
            self.assertNotEqual(digest, registration['root']['manifest_sha256'])
            deployment.switch(self.state, package, digest,
                expected=registration['root']['manifest_sha256'], request_id=str(uuid.uuid4()))
            registration = self.prepare(dict(package=str(package), manifest_sha256=digest))
            if count == 19:
                with self.assertRaisesRegex(ValueError, 'storage is full'):
                    self.install(registration, before['registry']['cycle_id'])
                self.assertEqual(self.load(), before)
                break
            self.install(registration, before['registry']['cycle_id'])
            self.install(registration, before['registry']['cycle_id'])
            entries = manager.intents(self.state)
            self.assertEqual(len(entries), count)
            pool = self.state/manager.DIRECTORY
            if count == 16:
                original = {p:(p.stat().st_ino, p.read_bytes()) for p in pool.iterdir()}
            if count > 16:
                self.assertEqual(original, {p:(p.stat().st_ino, p.read_bytes()) for p in pool.iterdir()})
                cycle = registration['registry']['cycle_id']
                path = entries[cycle]['committed']
                self.assertEqual(path.parent.name, manager.RESERVE_DIRECTORY)
                self.assertEqual(manager.load(self.state, deployment.read_descriptor(self.state))['state'],
                                 self.load())
                duplicate = pool/(cycle+'.json.new')
                first = next(iter(original))
                backup = self.state/'saved-for-duplicate-test'
                first.rename(backup)
                try:
                    duplicate.touch()
                    with self.assertRaisesRegex(ValueError, 'duplicate version registration'):
                        manager.intents(self.state)
                finally:
                    duplicate.unlink()
                    backup.rename(first)

    def test_interrupted_explicit_repair_keeps_predecessor_and_resumes_one_cycle(self):
        self.install();spent = self.consume();repaired = self.repair()
        original = os.replace
        def fail(src,dst,**kwargs):
            fd = kwargs.get('dst_dir_fd')
            if (str(src)=='policy.pending' and fd is not None and
                Path(os.readlink('/proc/self/fd/'+str(fd))).name == 'version-selection'):
                raise OSError('repair before rename')
            return original(src,dst,**kwargs)
        with mock.patch.object(os,'replace',side_effect=fail),self.assertRaises(OSError):
            self.install(repaired,spent['registry']['cycle_id'])
        with self.assertRaises(ValueError):self.load()
        self.install(repaired,spent['registry']['cycle_id'])
        value = self.load()
        self.assertEqual(value['revision'],spent['revision']+1)
        self.assertIsNone(value['switch'])
        path = self.state/manager.DIRECTORY/(repaired['registry']['cycle_id']+'.json')
        self.assertEqual(json.loads(path.read_bytes())['previous'],spent)
        self.assertEqual((self.state/'ledger.json').read_bytes(),self.core_before)
        self.assertEqual(manager.load(self.state,deployment.read_descriptor(self.state))['state'],value)

    def test_registration_requires_owned_locks_and_durable_stop(self):
        for name in ('deployment.lock','guardian.lock','writer.lock'):
            with deployment.claim(self.state,name=name),self.assertRaises(BlockingIOError):self.install()
        with store.Store(self.state,self.binding['service_id']) as writer:
            writer.transact(dict(id=str(uuid.uuid4()),expected_revision=writer.state['revision'],
                                 operation='desired',args=dict(state='RUNNING')))
        before = (self.state/'ledger.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'stopped authority'):self.install()
        self.assertEqual((self.state/'ledger.json').read_bytes(),before)
        self.assertFalse(manager.present(self.state))

    def test_published_missing_state_never_resets(self):
        self.install();spent = self.consume()
        shutil.rmtree(self.state/'version-selection')
        with self.assertRaises(OSError):self.install()
        self.assertFalse((self.state/'version-selection').exists())
        self.assertTrue((self.state/'version-selection.json').exists())
        self.assertTrue(spent['switch'])

    def test_missing_selected_intent_blocks_launch_without_resetting_state(self):
        self.install();spent = self.consume()
        path = self.state/manager.DIRECTORY/(spent['registry']['cycle_id']+'.json')
        path.unlink()
        with self.assertRaisesRegex(ValueError,'registration is missing'):
            manager.load(self.state,deployment.read_descriptor(self.state))
        self.assertEqual(self.load(),spent)
        self.assertEqual((self.state/'ledger.json').read_bytes(),self.core_before)


class QualificationScopeTests(unittest.TestCase):
    def test_identical_records_only_share_verification_inside_one_registration(self):
        from tools.serve_recovery import profile_evidence, profile_live_reuse
        check = profile_evidence._validate_live_record
        record = {'profile': 'primary', 'reused_business': {'history': [1, 2]}}
        with mock.patch.object(profile_live_reuse, 'validate') as validate:
            with profile_evidence.qualification_scope():
                check(record)
                check(copy.deepcopy(record))
                self.assertEqual(validate.call_count, 1)
                record['reused_business']['history'].append(3)
                check(record)
                self.assertEqual(validate.call_count, 2)
            with profile_evidence.qualification_scope():
                check(record)
            check(record)
            self.assertEqual(validate.call_count, 4)

    def test_failure_never_authorizes_a_second_copy(self):
        from tools.serve_recovery import profile_evidence, profile_live_reuse
        record = {'profile': 'light', 'reused_business': {}}
        with mock.patch.object(profile_live_reuse, 'validate',
                               side_effect=ValueError('invalid history')) as validate:
            with profile_evidence.qualification_scope():
                for _ in range(2):
                    with self.assertRaisesRegex(ValueError, 'invalid history'):
                        profile_evidence._validate_live_record(record)
            self.assertEqual(validate.call_count, 2)

    def test_verified_direct_predecessor_is_reused_only_for_identical_content(self):
        from tools.serve_recovery import profile_evidence, profile_live_reuse
        older = {'profile': 'primary', 'reused_business': {'history': [1]}}
        newer = {'profile': 'primary', 'reused_business': {'history': [1, 2]}}

        def validate(value, *, on_verified_predecessor=None):
            if value == newer:
                on_verified_predecessor(profile_live_reuse.record_hash(older))

        with mock.patch.object(profile_live_reuse, 'validate', side_effect=validate) as check:
            with profile_evidence.qualification_scope():
                profile_evidence._validate_live_record(newer)
                profile_evidence._validate_live_record(copy.deepcopy(older))
                changed = copy.deepcopy(older)
                changed['reused_business']['history'].append(3)
                profile_evidence._validate_live_record(changed)
                self.assertEqual([call.args[0] for call in check.call_args_list], [newer, changed])
            with profile_evidence.qualification_scope():
                profile_evidence._validate_live_record(older)
                self.assertEqual(check.call_count, 3)

    def test_both_capacities_can_reuse_a_nonadjacent_verified_release(self):
        from tools.serve_recovery import profile_evidence, profile_live_reuse
        histories = {
            role: [dict(profile=role, revision=i) for i in range(20)]
            for role in ('primary', 'light')
        }

        def validate(value, *, on_verified_predecessor=None):
            for prior in histories[value['profile']][:value['revision']]:
                on_verified_predecessor(profile_live_reuse.record_hash(prior))

        with mock.patch.object(profile_live_reuse, 'validate', side_effect=validate) as walk:
            with profile_evidence.qualification_scope():
                for history in histories.values():
                    profile_evidence._validate_live_record(history[-1])
                for history in histories.values():
                    profile_evidence._validate_live_record(copy.deepcopy(history[-5]))
                self.assertEqual(walk.call_count, 2)
                changed = dict(histories['light'][-5], observation='changed')
                profile_evidence._validate_live_record(changed)
                self.assertEqual(walk.call_count, 3)

    def test_sibling_leaf_checks_its_edge_before_reusing_verified_ancestry(self):
        from tools.serve_recovery import profile_evidence as evidence
        from tools.serve_recovery import profile_live_reuse as live

        parent = dict(profile='primary', format=live.EVAL_RUN_FROZEN_RANGE_RECORD)
        envelope = {'previous': 'encoded parent'}
        leaf = dict(profile='primary', format=live.EVAL_LABEL_PRIMARY_RECORD,
                    reused_business=envelope)
        parent_hash = live.record_hash(parent)
        leaf_hash = live.record_hash(leaf)
        verify_leaf = live.validate
        notified = []
        with (mock.patch.dict(live.EVAL_LABEL_PRIMARY_REVIEWED, primary=leaf_hash),
              mock.patch.dict(live.EVAL_RUN_FROZEN_RANGE_REVIEWED, primary=parent_hash),
              mock.patch.object(live, 'previous_record', return_value=parent) as unpack,
              mock.patch.object(live, '_reuse_envelope', return_value=envelope) as edge,
              mock.patch.object(live, 'validate') as walk):
            with evidence.qualification_scope():
                evidence._validate_live_record(parent)
                walk.reset_mock()
                verify_leaf(leaf, on_verified_predecessor=notified.append)
                self.assertEqual(notified, [parent_hash])
                walk.assert_not_called()
                edge.assert_called_once_with(leaf, parent, parent_hash)
                edge.return_value = {'previous': 'different edge'}
                with self.assertRaisesRegex(ValueError, 'predecessor differs'):
                    verify_leaf(leaf, on_verified_predecessor=notified.append)
                edge.return_value = envelope
                unpack.return_value = dict(parent, modified=True)
                with self.assertRaisesRegex(ValueError, 'lost its issued predecessor'):
                    verify_leaf(leaf, on_verified_predecessor=notified.append)
                unpack.return_value = parent
                verify_leaf(leaf)
                walk.assert_called_once_with(parent, on_verified_predecessor=None)
                walk.reset_mock()
            verify_leaf(leaf, on_verified_predecessor=notified.append)
            walk.assert_called_once()

    def test_rejected_record_does_not_authorize_its_reported_predecessor(self):
        from tools.serve_recovery import profile_evidence, profile_live_reuse
        older, newer = {'history': [1]}, {'history': [1, 2]}

        def validate(value, *, on_verified_predecessor=None):
            if value == newer:
                on_verified_predecessor(profile_live_reuse.record_hash(older))
                raise ValueError('rejected record')

        with mock.patch.object(profile_live_reuse, 'validate', side_effect=validate) as check:
            with profile_evidence.qualification_scope():
                with self.assertRaisesRegex(ValueError, 'rejected record'):
                    profile_evidence._validate_live_record(newer)
                profile_evidence._validate_live_record(older)
                self.assertEqual(check.call_count, 2)


if __name__ == '__main__':
    unittest.main()
