"""The handoff cannot infer installed capacity or revision from narrative history."""
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import hashlib
from io import StringIO
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.ci import client_handoff, serve_handoff as handoff


class ServeHandoffTest(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp)
        self.git('init', '-q')
        self.ref = 'evidence/example/issued.json'
        self.primary, self.fallback, self.engine = ('a' * 64, 'b' * 64, 'c' * 64)
        self.record = dict(status='PASS', publication=dict(
            publication_revision=24, status='PASS', primary=self.primary, fallback=self.fallback,
            engine=self.engine, model_starts=0, desired='STOPPED'))
        self.delivery = dict(revision=24, evidence=self.ref, state='STOPPED',
                             primary_manifest_sha256=self.primary,
                             fallback_manifest_sha256=self.fallback,
                             binary_sha256=self.engine, new_gpu_starts=0)
        self.rows = [dict(id='Q02', latest_release=self.delivery),
                     dict(id='R08', remaining_required=['hard bound'])]
        self.pending = dict(observed_packages=dict(primary=self.primary, fallback=self.fallback),
                            observed_on_revision=24, condition='bundled client',
                            package_status='observed_on_installed_pair')
        self.queue = dict(registration=self.ref, registered_baseline=24,
                          bounded_next=dict(registered_revision=24, tracks=[]),
                          conditional_deployment_blockers=[self.pending])
        self.ledger = dict(goal_state='active', tasks=self.rows, execution_queue=self.queue)
        self.status = (f"## 当前实际默认\n**默认 rev24** [回执]({self.ref})\n"
                       f"| 主服务包清单 | `{self.primary}` |\n"
                       f"| 回退服务包清单 | `{self.fallback}` |\n"
                       f"| 默认引擎 | `{self.engine}` |\n"
                       "## 全部任务进展与剩余缺口\n历史默认 rev12\n")

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root).decode().strip()

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data)

    def commit(self):
        self.write(handoff.GOALS, json.dumps(self.ledger))
        self.write('docs/' + self.ref, json.dumps(self.record))
        self.write(handoff.STATUS, self.status)
        self.git('add', '.')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                 'commit', '-qm', 'handoff')
        return self.git('rev-parse', 'HEAD')

    def test_frozen_revision_preserves_history_and_ignores_working_tree(self):
        first = self.commit()
        self.status = '历史默认 rev12\n' + self.status
        self.commit()
        self.write(handoff.STATUS, '默认 rev100')
        result = handoff.snapshot(self.root, first, check=True)
        self.assertIsNone(result['standalone_client'])
        self.assertIn('旧快照', handoff.job_summary(result))
        self.assertEqual(result['remaining'], {'R08': ['hard bound']})
        self.assertFalse(result['installed_checked'])
        self.assertIsNone(result['long_run'])
        self.assertEqual(result['publication']['publication_revision'], 24)
        current = handoff.snapshot(self.root, 'HEAD')
        self.assertIn('rev12', current['summary_warning'])
        with self.assertRaisesRegex(ValueError, 'rev12'):
            handoff.snapshot(self.root, 'HEAD', check=True)

    def clients(self):
        def store(path, value):
            text = json.dumps(value)
            self.write(path, text)
            return hashlib.sha256(text.encode()).hexdigest()

        self.write('tools/ci/client_handoff.py', '# supported')
        previous = None
        for name in ('previous', 'current'):
            files = {path: store(path, [name, path]) for path in client_handoff.FILES}
            guide = f'evidence/{name}/README.md'
            digest = hashlib.sha256(name.encode()).hexdigest()
            row = dict(reader_delivery=guide, sha256=digest, package=client_handoff.PACKAGE,
                       state='source_and_standalone_verified')
            proof = dict(files=files, final_archive_sha256=digest)
            receipt = dict(inputs=files.copy(), artifacts={})
            if previous:
                row.update(prior_reader_delivery=previous['reader_delivery'], prior_sha256=previous['sha256'])
                proof['previous_archive_sha256'] = previous['sha256']
                receipt['inputs'][readback] = last
            stage = f'docs/evidence/{name}/'
            readback = stage + 'readback.json'
            last = store(readback, proof)
            receipt['artifacts'][readback] = last
            receipt['artifacts']['docs/' + guide] = store('docs/' + guide, name)
            store(stage + 'change-validation.json', receipt)
            previous = row
            key = 'chat_responses_client_handoff' + ('_previous' if name == 'previous' else '')
            self.queue[key] = row
        return self.commit()

    def test_client_handoff_uses_selected_tree_and_static_job_summary(self):
        commit = self.clients()
        self.write(client_handoff.FILES[-1], 'uncommitted candidate')
        self.write('docs/evidence/previous/readback.json', 'uncommitted archive')
        view = handoff.snapshot(self.root, commit, check=True)
        pair = view['standalone_client']
        self.assertFalse(pair['archives_checked'])
        self.assertEqual(pair['files'], 8)
        self.assertEqual(pair['package'], client_handoff.PACKAGE)
        summary = handoff.job_summary(view)
        output = StringIO()
        with redirect_stdout(output):
            handoff.describe(view)
        for name in ('current', 'previous'):
            digest = hashlib.sha256(name.encode()).hexdigest()
            guide = f'docs/evidence/{name}/README.md'
            self.assertEqual(pair[name], dict(sha256=digest, guide=guide))
            self.assertIn(guide, output.getvalue())
            self.assertIn(digest[:12], output.getvalue())
            self.assertIn(digest[:12], summary)
            self.assertNotIn(guide, summary)
        self.assertIn('未读取独立包实物', summary)
        self.assertFalse((self.root / 'build').exists())
        with self.assertRaisesRegex(ValueError, 'proof|sources'):
            handoff.snapshot(self.root, self.commit(), check=True)

    def test_followup_identity_and_snapshot_drift_are_visible(self):
        self.check_pinned_client(client_handoff.FOLLOWUP, 'tool_followup_client', '工具续答',
                                 'tools/serve_responses/write_client.py')

    def test_project_title_identity_and_snapshot_drift_are_visible(self):
        self.check_pinned_client(client_handoff.PROJECT_TITLE, 'project_title_client', '项目标题与引用',
                                 'tools/examples/js/response_project_title.mjs')

    def check_pinned_client(self, client, key, label, changed):
        pinned = self.clients()
        self.assertIsNone(handoff.snapshot(self.root, pinned, check=True)[key])
        sources = {}
        for name in client.files:
            if name not in client_handoff.FILES:
                self.write(name, name)
            sources[name] = hashlib.sha256((self.root / name).read_bytes()).hexdigest()
        pinned = self.commit()
        folder = f'docs/evidence/{key.replace("_", "-")}/'
        digest = '1' * 64
        self.queue[client.key] = dict(
            reader_delivery=folder[5:] + 'README.md', sha256=digest, source_commit=pinned,
            package=client.package, state='source_and_standalone_verified')
        self.write(folder + 'README.md', 'read me')
        self.write(folder + 'readback.json', json.dumps(dict(files=sources, source_commit=pinned,
                                                            final_archive_sha256=digest)))
        hashes = {folder + k: hashlib.sha256((self.root / folder / k).read_bytes()).hexdigest()
                  for k in ('README.md', 'readback.json')}
        self.write(folder + 'change-validation.json', json.dumps(dict(inputs=sources, artifacts=hashes)))
        view = handoff.snapshot(self.root, self.commit(), check=True)
        self.assertTrue(view[key]['matches_tree'])
        self.assertFalse(view[key]['archives_checked'])
        self.assertIn(digest[:12], handoff.job_summary(view))
        self.assertNotIn(folder, handoff.job_summary(view))
        self.assertIn(label, handoff.client_summary(view))
        self.write(changed, 'updated')
        view = handoff.snapshot(self.root, self.commit(), check=True)
        self.assertFalse(view[key]['matches_tree'])
        self.assertIn('构建需原提交', handoff.job_summary(view))
        self.write(folder + 'readback.json', '{}')
        with self.assertRaisesRegex(ValueError, 'proof'):
            handoff.snapshot(self.root, self.commit(), check=True)

    def test_client_handoff_rejects_previous_pointer_and_receipt_drift(self):
        self.clients()
        current = self.queue['chat_responses_client_handoff']
        for name, value in [('prior_sha256', 'a' * 64), ('prior_reader_delivery', 'evidence/wrong/README.md')]:
            original = current[name]
            current[name] = value
            with self.assertRaisesRegex(ValueError, 'rollback'):
                handoff.snapshot(self.root, self.commit(), check=True)
            current[name] = original
        receipt = 'docs/evidence/current/change-validation.json'
        data = json.loads((self.root / receipt).read_text())
        data['inputs']['docs/evidence/previous/readback.json'] = 'b' * 64
        self.write(receipt, json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'rollback'):
            handoff.snapshot(self.root, self.commit(), check=True)

    def test_client_handoff_rejects_only_previous_artifact_change(self):
        self.clients()
        self.write('docs/evidence/previous/README.md', 'unrelated version')
        with self.assertRaisesRegex(ValueError, 'proof'):
            handoff.snapshot(self.root, self.commit(), check=True)

    def test_client_handoff_rejects_wrong_prior_in_rehashed_readback(self):
        self.clients()
        readback = 'docs/evidence/current/readback.json'
        receipt = 'docs/evidence/current/change-validation.json'
        proof = json.loads((self.root / readback).read_text())
        proof['previous_archive_sha256'] = 'd' * 64
        text = json.dumps(proof)
        self.write(readback, text)
        data = json.loads((self.root / receipt).read_text())
        data['artifacts'][readback] = hashlib.sha256(text.encode()).hexdigest()
        self.write(receipt, json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'rollback'):
            handoff.snapshot(self.root, self.commit(), check=True)

    def test_next_release_conditions_are_visible_even_without_pending_packages(self):
        self.queue['conditional_deployment_blockers'] = []
        self.queue['next_integrated_release'] = dict(
            state='not_scheduled', registered_parent=24,
            program_state_handoff=dict(condition='Both versions', status='required_before_switch'),
            program_choice=dict(condition='Both builds', dependency='Check rollback'),
            other=dict(note='not a condition'))
        self.commit()
        summary = self.root / 'summary.md'
        summary.write_text('Earlier step\n')
        output = StringIO()
        with patch.object(handoff, 'ROOT', self.root), patch('sys.argv', ['handoff', '--check']), \
                patch.dict('os.environ', GITHUB_STEP_SUMMARY=str(summary), GITHUB_ACTIONS='true'), \
                redirect_stdout(output), redirect_stderr(StringIO()):
            handoff.main()
            success = summary.read_text()
            self.assertTrue(success.startswith('Earlier step\n'))
            self.assertIn('rev24', success)
            self.assertIn('条件性部署记录 0 项，下次发行单列条件 2 项', success)
            for text in ('Both versions', 'required_before_switch', 'Both builds', 'Check rollback'):
                self.assertIn(text, output.getvalue())
                self.assertNotIn(text, success)
            self.queue['next_integrated_release']['registered_parent'] = 22
            self.commit()
            with self.assertRaises(SystemExit) as failure:
                handoff.main()
            self.assertEqual(failure.exception.code, 2)
            self.assertEqual(summary.read_text(), success)

    def test_text_includes_dependencies_impact_and_timing_during_a_pause(self):
        tracks = [
            dict(task='cold admission', level=2, depends_on=['maintenance', 'exclusive device'],
                 blocks='cold guarantee only', user_window='deferred', estimate='half a day'),
            dict(task='listen', level='human', depends_on=['retained speech']),
            dict(task='soak', level='operator', estimate='24 hours'),
        ]
        self.queue['bounded_next']['tracks'] = tracks
        commit = self.commit()
        view = handoff.snapshot(self.root, commit, check=True)
        rendered = StringIO()
        with redirect_stdout(rendered):
            handoff.describe(view)
        output = rendered.getvalue()
        self.assertIn('需单独满足的保证 · 3 项', output)
        for line in ('- L2 · cold admission', '窗口 · deferred', '依赖 · maintenance',
                     '依赖 · exclusive device', '影响 · cold guarantee only', '预计 · half a day',
                     '- 人工复核 · listen', '- 用户执行 · soak', '预计 · 24 hours'):
            self.assertIn(line, output)
            self.assertNotIn(line, handoff.job_summary(view))
        self.assertNotIn('cold admission', handoff.job_summary(view))
        self.assertEqual(view['tracks'], tracks)

    def test_older_track_without_optional_fields_remains_readable(self):
        rendered = StringIO()
        with redirect_stdout(rendered):
            handoff.describe_track(dict(task='legacy', depends_on='one window'))
        self.assertEqual(rendered.getvalue().splitlines(), [
            '- 级别未记录 · legacy', '  依赖 · one window'])

    def test_status_cannot_replace_the_structured_facts(self):
        pub = self.record['publication']
        for text in (self.status.replace('默认 rev24', '默认 rev25'),
                     self.status.replace(self.ref, 'different'),
                     self.status.replace(self.fallback, self.primary),
                     self.status.replace('当前实际默认', 'old'),
                     self.status + self.status):
            with self.subTest(text=text[:40]), self.assertRaises(ValueError):
                handoff.check_summary(text, pub, self.ref)

    def test_pair_role_revision_and_receipt_are_bound(self):
        for obj, key, new in ((self.record, 'status', 'FAIL'),
                              (self.record['publication'], 'fallback', self.primary),
                              (self.delivery, 'state', 'RUNNING'),
                              (self.delivery, 'evidence', 'old/issued.json'),
                              (self.delivery, 'binary_sha256', self.fallback),
                              (self.queue, 'registered_baseline', 23),
                              (self.queue['bounded_next'], 'registered_revision', 23),
                              (self.pending, 'observed_on_revision', 23),
                              (self.pending['observed_packages'], 'primary', self.fallback)):
            saved = obj[key]
            obj[key] = new
            with self.subTest(field=key), self.assertRaises(ValueError):
                handoff.check_identity(self.ledger, self.record)
            obj[key] = saved

    def test_old_package_observation_can_remain_open_for_review(self):
        self.pending.update(package_status='requires_package_review', observed_on_revision=22)
        self.commit()
        pending, = handoff.snapshot(self.root, 'HEAD', check=True)['deployment_conditions']
        self.assertEqual(pending['package_status'], 'requires_package_review')

    def test_stale_operator_hours_are_not_current_progress(self):
        self.queue['current_soak_operator'] = dict(publication_revision=22, receipt=self.ref,
                                                   hours_run=24)
        with self.assertRaisesRegex(ValueError, 'Long-run handoff rev22.*registered rev24'):
            handoff.check_identity(self.ledger, self.record)

    def test_unversioned_queue_cannot_prove_current_work(self):
        del self.queue['bounded_next']['registered_revision']
        with self.assertRaisesRegex(ValueError, 'revisioned bounded queue'):
            handoff.check_identity(self.ledger, self.record)

    def test_recorded_owner_hours_and_plan_agree_with_q03(self):
        common = dict(receipt=self.ref, hours_run=0, plan_sha256='d' * 64)
        self.record['day'] = dict(plan_sha256=common['plan_sha256'])
        current = dict(revision=24, owner='user', **common)
        self.rows.append(dict(id='Q03', current_day_handoff=current))
        self.queue['current_soak_operator'] = dict(publication_revision=24, owned_by='user',
                                                   **common)
        handoff.check_identity(self.ledger, self.record)
        for key, value in [('owner', 'agent'), ('hours_run', 24), ('plan_sha256', 'e' * 64)]:
            saved = current[key]
            current[key] = value
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, 'Q03'):
                handoff.check_identity(self.ledger, self.record)
            current[key] = saved
        del self.queue['current_soak_operator']['plan_sha256']
        handoff.check_identity(self.ledger, self.record)
        self.record['day']['plan_sha256'] = 'f' * 64
        with self.assertRaisesRegex(ValueError, 'Q03'):
            handoff.check_identity(self.ledger, self.record)

    def test_separate_day_receipt_freezes_the_issued_pair_and_its_owner(self):
        ref = 'evidence/after-registration/day.json'
        self.record['approval_sha256'] = '9' * 64
        plan = 'd' * 64
        native = dict(revision=24, owner='user', hours_executed=0, supplement=ref,
                      plan_sha256=plan, package=dict(manifest_sha256=self.primary),
                      source='c' * 40)
        self.rows.append(dict(id='Q03', current_native_day_handoff=native,
            current_day_handoff=dict(owner='user', revision=24, receipt=self.ref,
                                      hours_run=0, plan_sha256=plan)))
        day = dict(format='q4t-managed-soak-v1', publication=self.record['publication'],
                   registration=self.ref, approval=self.record['approval_sha256'],
                   day_owned_by='user', checked=True, hours_executed=0, model_starts=0,
                   audio_pairs=25, styles=['fast', 'slow'], business_requests=7250,
                   first_hour_business=304, source=native['source'], package=native['package'],
                   plan_sha256=plan)
        operator = self.queue['current_soak_operator'] = dict(
            publication_revision=24, receipt=self.ref, owned_by='user', hours_run=0,
            plan_sha256=plan, supplement=ref)
        def attached(data):
            raw = json.dumps(data)
            operator['supplement_sha256'] = hashlib.sha256(raw.encode()).hexdigest()
            return handoff.operator_record(self.ledger, self.record, {'docs/'+ref: raw}.__getitem__)
        handoff.check_identity(self.ledger, attached(day))
        self.assertNotIn('day', self.record)
        for hours in (24, False, 0.0):
            with (self.subTest(hours=hours),
                  patch.dict(operator, hours_run=hours),
                  patch.dict(self.rows[-1]['current_day_handoff'], hours_run=hours),
                  patch.dict(native, hours_executed=hours),
                  self.assertRaisesRegex(ValueError, 'Q03')):
                handoff.check_identity(self.ledger, attached(day))
        for key, value in [('approval', 'e'*64), ('checked', False), ('plan_sha256', 'a'*64),
                           ('registration', 'other'), ('styles', ['slow']), ('audio_pairs', 2),
                           ('hours_executed', 24), ('hours_executed', False),
                           ('hours_executed', 0.0), ('day_owned_by', 'agent')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                attached(dict(day, **{key: value}))
        with self.assertRaises(ValueError):
            handoff.operator_record(self.ledger, self.record, lambda _: '{}')
        for name in ('/tmp/plan.json', '.q4t-work/../plan.json', 'build/plan.json'):
            with self.assertRaises(ValueError):
                handoff.private_day(dict(day, plan=name), self.root)

    def test_delivery_channel_rule_preserves_old_snapshots(self):
        self.queue.update(source_condition_version=1,
                          registration_case=dict(issue=11, level=2, installed=False,
                                                 evidence='evidence/prompt/README.md'))
        before = self.commit()
        self.queue['source_condition_version'] = 2
        with self.assertRaisesRegex(ValueError, 'L2 delivery channel: 11'):
            handoff.snapshot(self.root, self.commit(), check=True)
        old = handoff.snapshot(self.root, before, check=True)
        self.assertEqual(old['deployment_counts']['total'], 1)
        path = 'evidence/prompt/change-validation.json'
        self.write('docs/' + path, '{"level":2}')
        self.queue['registration_case'].update(state='source_verified_pending_integrated_release',
                                               evidence=path)
        self.pending.update(source_cases={'11': path}, package_status='source_qualified_not_in_registered_pair')
        latest = handoff.snapshot(self.root, self.commit(), check=True)
        self.assertEqual(latest['deployment_conditions'][0]['source_cases'], {'11': path})
        self.assertEqual(latest['deployment_counts']['source_mapping']['issues'], 1)

    def test_source_cases_remain_separate_from_installed_observations(self):
        before = self.commit()
        path = 'evidence/test/change-validation.json'
        self.write('docs/' + path, '{"level":2}')
        item = dict(state='source_verified_pending_integrated_release', evidence=path,
                    level=2, installed=False)
        self.queue.update(source_condition_version=1, first=dict(item, issue=7),
                          second=dict(item, issue=8))
        cases = {'7': path, '8': path}
        self.pending.update(source_cases=cases, package_status='source_qualified_not_in_registered_pair')
        view = handoff.snapshot(self.root, self.commit(), check=True)
        condition, = view['deployment_conditions']
        self.assertEqual(condition['source_cases'], cases)
        self.assertEqual(condition['evidence'], ['docs/' + path])
        counts = view['deployment_counts']
        self.assertEqual(counts['source_mapping'],
                         dict(conditions=1, other_conditions=0, issues=2, receipts=1))
        self.assertEqual(counts['by_status']['source_qualified_not_in_registered_pair'], 1)
        self.assertEqual(counts['by_status']['observed_on_installed_pair'], 0)
        with redirect_stdout(StringIO()) as out:
            handoff.describe(view)
        self.assertIn('#7 #8', out.getvalue())
        for text in (out.getvalue(), handoff.job_summary(view)):
            self.assertIn('1 项关联 2 个待随包验证的 Issue，对应 1 份不同的来源回执', text)
        self.assertNotIn(path, handoff.job_summary(view))
        self.write('docs/' + path, '{"level":1}')
        with self.assertRaisesRegex(ValueError, 'L2'):
            handoff.snapshot(self.root, self.commit(), check=True)
        del cases['8']
        with self.assertRaisesRegex(ValueError, 'Unassigned.*8'):
            handoff.snapshot(self.root, self.commit(), check=True)
        old = handoff.snapshot(self.root, before, check=True)
        self.assertNotIn('source_cases', old['deployment_conditions'][0])
        self.assertIsNone(old['deployment_counts']['source_mapping'])
        self.assertIn('Issue 和回执数未知', handoff.job_summary(old))

    def test_package_states_do_not_imply_source_or_delivery_counts(self):
        self.queue['source_condition_version'] = 1
        groups = self.queue['conditional_deployment_blockers']
        groups.extend([dict(self.pending, package_status='source_qualified_not_in_registered_pair'),
                       dict(condition='other gate', package_status='requires_package_review')])
        view = handoff.snapshot(self.root, self.commit(), check=True)
        counts = view['deployment_counts']
        self.assertEqual(counts, dict(total=3, by_status=dict(
            source_qualified_not_in_registered_pair=1, observed_on_installed_pair=1,
            requires_package_review=1, other=0),
            source_mapping=dict(conditions=0, other_conditions=3, issues=0, receipts=0)))
        self.assertIn('另查其余 3 项条件', handoff.job_summary(view))
        self.assertNotIn('other gate', handoff.job_summary(view))
        groups.clear()
        empty = handoff.snapshot(self.root, self.commit(), check=True)
        self.assertEqual(empty['deployment_counts']['source_mapping']['issues'], 0)
        self.assertEqual(empty['deployment_counts']['total'], 0)
        self.assertEqual(empty['remaining'], {'R08': ['hard bound']})

    def test_unrecognised_historical_status_stays_out_of_ci_markdown(self):
        self.pending['package_status'] = 'unreviewed text'
        view = handoff.snapshot(self.root, self.commit(), check=True)
        self.assertEqual(view['deployment_counts']['by_status']['other'], 1)
        self.assertNotIn('unreviewed text', handoff.job_summary(view))
        self.assertEqual(view['deployment_conditions'][0]['package_status'], 'unreviewed text')

    def test_no_claim_for_missing_deployment_evidence(self):
        self.pending.update(source_qualified='evidence/missing/change-validation.json')
        self.commit()
        with self.assertRaisesRegex(ValueError, 'Untracked'):
            handoff.snapshot(self.root, 'HEAD')

    def test_age_is_for_pinned_proof_not_latest_note_or_future_commit(self):
        ref = 'evidence/review/change-validation.json'
        self.pending['source_qualified'] = ref
        self.write('docs/' + ref, '{}')
        first = self.commit()
        when = int(self.git('show', '-s', '--format=%ct', first))
        self.status += 'new note\n'
        self.commit()
        view = handoff.snapshot(self.root, 'HEAD', check=True)
        repo = handoff.Snapshot(self.root)
        handoff.add_evidence_ages(repo, view, datetime.fromtimestamp(when + 120, timezone.utc))
        ages = view['deployment_conditions'][0]['evidence_age']
        self.assertEqual(ages['docs/' + ref], dict(commit=first, seconds=120))
        for wrong in (datetime.fromtimestamp(when), datetime.fromtimestamp(0, timezone.utc)):
            with self.assertRaises(ValueError):
                handoff.add_evidence_ages(repo, view, wrong)

    def test_shallow_checkout_does_not_invent_a_date(self):
        self.pending['source_qualified'] = 'evidence/review/change-validation.json'
        self.write('docs/' + self.pending['source_qualified'], '{}')
        self.commit()
        other = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.git('clone', '-q', '--depth=1', self.root.as_uri(), str(other))
        view = handoff.snapshot(other, 'HEAD', check=True)
        handoff.add_evidence_ages(handoff.Snapshot(other), view, datetime.now(timezone.utc))
        self.assertTrue(view['shallow_history'])
        self.assertEqual(list(view['deployment_conditions'][0]['evidence_age'].values()), [None])

    def test_explicit_installed_comparison_requires_device_records(self):
        self.commit()
        with self.assertRaises(FileNotFoundError):
            handoff.snapshot(self.root, 'HEAD', installed=self.root / 'empty')
        self.assertFalse((self.root / 'empty').exists())

    def prepare_day(self):
        self.build = self.root / 'build'
        self.plan = self.root / 'day/plan.json'
        self.plan.parent.mkdir()
        (self.build / 'service').mkdir(parents=True)
        self.required = 12 * 1024**3
        bundle = dict(package=str(self.build / 'service'), manifest_sha256=self.primary)
        self.plan.write_text(json.dumps(dict(
            output=str(self.plan.parent), package=bundle, profile='day',
            day_run_owner='user', source_commit='b' * 40)))
        identity = hashlib.sha256(self.plan.read_bytes()).hexdigest()
        self.record['day'] = dict(
            plan=str(self.plan), package=bundle, source='b' * 40, plan_sha256=identity,
            minimum_evidence_free_bytes=self.required, checked=True, disk_preflight=dict(
                ready=True, required_free_bytes=self.required, observed_free_bytes=2*self.required))
        common = dict(receipt=self.ref, hours_run=0, plan_sha256=identity)
        self.rows.append(dict(id='Q03', current_day_handoff=dict(
            revision=24, owner='user', **common)))
        self.queue['current_soak_operator'] = dict(publication_revision=24, owned_by='user',
                                                  **common)
        self.commit()
        self.registration = self.enterContext(patch.object(handoff, 'verify_registration'))
        self.usage = self.enterContext(patch.object(handoff.shutil, 'disk_usage'))

    def test_space_cli_uses_live_output_even_when_recorded_preflight_passed(self):
        self.prepare_day()
        original = self.plan.read_bytes()
        args = ['handoff', '--check', '--installed', str(self.build), '--soak-space']
        with patch.object(handoff, 'ROOT', self.root), patch.dict('os.environ', GITHUB_ACTIONS=''):
            self.usage.return_value.free = self.required - 1
            output = StringIO()
            with patch('sys.argv', args + ['--json']), redirect_stdout(output), \
                    self.assertRaises(SystemExit) as stop:
                handoff.main()
            self.assertEqual(stop.exception.code, 1)
            view = json.loads(output.getvalue())
            self.registration.assert_called_once_with(
                self.build, self.record['publication'], stopped_handoff=True)
            self.usage.assert_called_once_with(self.plan.parent)
            self.assertEqual(view['publication']['status'], 'PASS')
            self.assertEqual(view['long_run']['hours_run'], 0)
            space = view['soak_space']
            self.assertFalse(space['meets_reserve'])
            self.assertEqual(space['observed_free_bytes'], self.required - 1)
            self.assertEqual(space['required_free_bytes'], self.required)
            self.assertEqual(space['shortfall_bytes'], 1)
            self.assertIsNotNone(datetime.fromisoformat(space['observed_at']).utcoffset())
            self.usage.return_value.free = self.required
            output = StringIO()
            with patch('sys.argv', args), redirect_stdout(output):
                handoff.main()
            self.assertIn('达到空间门槛', output.getvalue())
            self.assertIn('缺口 0 字节', output.getvalue())
            self.assertEqual(self.plan.read_bytes(), original)

    def test_ordinary_handoff_does_not_touch_the_operator_plan_or_disk(self):
        self.prepare_day()
        self.plan.unlink()
        for installed in (None, self.build):
            view = handoff.snapshot(self.root, 'HEAD', installed=installed)
            self.assertNotIn('soak_space', view)
        with self.assertRaisesRegex(ValueError, '--installed'):
            handoff.snapshot(self.root, 'HEAD', soak_space=True)
        with self.assertRaisesRegex(ValueError, 'regular day plan'):
            handoff.snapshot(self.root, 'HEAD', installed=self.build, soak_space=True)
        self.usage.assert_not_called()

    def test_space_check_rejects_stale_registration_and_changed_plan_before_measurement(self):
        self.prepare_day()
        self.registration.side_effect = ValueError('Unsettled selection')
        with self.assertRaisesRegex(ValueError, 'Unsettled'):
            handoff.snapshot(self.root, 'HEAD', installed=self.build, soak_space=True)
        self.registration.side_effect = None
        self.plan.write_bytes(self.plan.read_bytes() + b'\n')
        with self.assertRaisesRegex(ValueError, 'digest'):
            handoff.snapshot(self.root, 'HEAD', installed=self.build, soak_space=True)
        self.usage.assert_not_called()

    def test_space_cannot_be_inferred_from_a_different_output_primary_or_reserve(self):
        self.prepare_day()
        day = self.record['day']
        operator = self.queue['current_soak_operator']
        for change in (dict(source='c' * 40), dict(package={}),
                       dict(minimum_evidence_free_bytes=1)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                handoff.observe_soak_space(day | change, operator, self.primary, self.build)
        with self.assertRaisesRegex(ValueError, 'primary'):
            handoff.observe_soak_space(day, operator, self.fallback, self.build)
        other = self.root / 'elsewhere/plan.json'
        self.write(other, self.plan.read_text())
        with self.assertRaisesRegex(ValueError, 'output directory'):
            handoff.observe_soak_space(day | dict(plan=str(other)), operator, self.primary, self.build)
        self.usage.assert_not_called()

    def test_missing_measurement_is_an_error_even_if_old_sample_passed(self):
        self.prepare_day()
        self.usage.side_effect = OSError('no live sample')
        output, error = StringIO(), StringIO()
        with patch.object(handoff, 'ROOT', self.root), redirect_stdout(output), \
                patch('sys.argv', ['handoff', '--installed', str(self.build), '--soak-space']), \
                redirect_stderr(error), self.assertRaises(SystemExit) as stop:
            handoff.main()
        self.assertEqual(stop.exception.code, 2)
        self.assertIn('no live sample', error.getvalue())
        self.assertEqual(output.getvalue(), '')

    def test_missing_duplicate_and_outside_queue_pointers_fail(self):
        self.queue['registration'] = 'evidence/../../other/issued.json'
        self.commit()
        with self.assertRaisesRegex(ValueError, 'path'):
            handoff.snapshot(self.root, 'HEAD')
        for tasks in ([], self.rows * 2):
            self.ledger['tasks'] = tasks
            with self.assertRaises(ValueError):
                handoff.check_identity(self.ledger, self.record)
