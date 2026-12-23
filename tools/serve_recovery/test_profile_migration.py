"""Qualified migration representation and real journal faults; CPU fixtures only."""
import copy
import hashlib
import json
import os
import uuid
from unittest import mock
import unittest

from tools.serve_recovery import access_store, ledger, profile_contract, profile_store
from tools.serve_recovery import profile_migration as migration, profile_policy as policy
from tools.serve_recovery import test_native_bundle, test_profile_integration


def bind_records(registry, records):
    """Re-sign explicit CPU observations, never actual model qualification."""
    evidence = {}
    for name, record in records.items():
        record.update(identity=copy.deepcopy(registry['identity']),
                      capacity=copy.deepcopy(registry['profiles'][name]))
        record['capabilities']['protocol_source_sha256'] = registry['identity']['protocol_sha256']
        record['configuration']['protocol_sha256'] = registry['identity']['protocol_sha256']
        sha = hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()
        registry['qualifications'][name] = profile_contract.qualification(name,
            record['capacity'], record['identity'], record['capabilities'],
            record['configuration'], record['startup_memory'], sha)
        evidence[name] = dict(record=record, sha256=sha)
    return evidence


class ClientRecoveryHistoryTests(unittest.TestCase):
    def setUp(self):
        from tools.serve_recovery import profile_live_reuse as live
        self.project = live.client_recovery_capabilities
        self.prior = {name: {'retained': [True, 2]} for name in (
            'chatkit', 'files', 'uploads', 'conversations', 'stored_chat', 'vector_stores',
            'responses', 'template', 'other')}
        self.prior['responses']['output_items'] = ['local_shell_call', 'apply_patch_call']
        self.prior['template']['renderer_source_sha256'] = (
            'd79795deb5ac52a6ba559a673439b440d5e6c9168a3f02e2fec67878d58b874d')

    def test_reconstruction_leaves_original_and_unrelated_fields_intact(self):
        prior = copy.deepcopy(self.prior)
        current = self.project(self.prior)
        self.assertEqual(self.prior, prior)
        self.assertEqual(self.project(current, reverse=True), prior)
        self.assertEqual(current['responses']['output_items'],
                         ['local_shell_call', 'computer_call', 'apply_patch_call'])
        self.assertIs(current['chatkit']['session_status']['client_secret'], False)
        self.assertFalse(current['stored_chat']['history']['sse_header_confirms_commit'])
        for key in current.keys() - prior.keys():
            with self.subTest(key=key), self.assertRaises(ledger.LedgerError):
                self.project(dict(prior, **{key: current[key]}))
            missing = current.copy()
            del missing[key]
            with self.subTest(key=key), self.assertRaises(ledger.LedgerError):
                self.project(missing, reverse=True)
        with self.assertRaises(ledger.LedgerError):
            self.project(dict(prior, files=current['files']))
        current['other'] = {'new': 1}
        self.assertNotEqual(self.project(current, reverse=True), prior)

    def test_reconstruction_rejects_changed_types_receipts_and_history(self):
        for mutate in (
                lambda c: c['file_resource_retry'].update(file_delete=1),
                lambda c: c['agent_session_write_retry'].update(events='repeat'),
                lambda c: c['application_write_retry']['methods'].append('GET'),
                lambda c: c['chatkit']['session_status'].update(client_secret=0),
                lambda c: c['stored_chat']['history'].update(legacy_tagged=True),
                lambda c: c['vector_stores']['write_retry'].update(search=True),
                lambda c: c['uploads']['creation_receipt'].update(retention_seconds=86400.0),
                lambda c: c['files']['creation_receipt'].update(match='body'),
                lambda c: c.pop('conversations'),
                lambda c: c['responses']['output_items'].reverse(),
                lambda c: c['responses']['computer'].update(automatic_execution=0),
                lambda c: c['template'].update(renderer_source_sha256='0' * 64)):
            current = self.project(self.prior)
            mutate(current)
            with self.subTest(mutate=mutate), self.assertRaises(ledger.LedgerError):
                self.project(current, reverse=True)


class StoredWriteHistoryTests(unittest.TestCase):
    def setUp(self):
        from tools.serve_recovery import profile_live_reuse as live
        self.project = live.stored_write_sections
        self.prior = dict(responses=dict(programmatic_tools=dict(enabled=True)),
                          evals=dict(metrics=['meteor']), batches=dict(enabled=True),
                          application_state=dict(isolated_io=True))

    def test_reconstruction_preserves_predecessor_and_rejects_duplicate_additions(self):
        original = copy.deepcopy(self.prior)
        current = self.project(self.prior)
        self.assertEqual(self.prior, original)
        self.assertEqual(self.project(current, reverse=True), original)
        with self.assertRaises(ledger.LedgerError):
            self.project(current)
        current['evals']['metrics'] = ['unreviewed']
        self.assertNotEqual(self.project(current, reverse=True), original)

    def test_reverse_requires_complete_receipts_and_exact_json_types(self):
        for section, item, field, changed in (
                ('responses', 'programmatic_tools', 'program_state_versions', [True, 2]),
                ('responses', 'creation_retry', 'status', 409.0),
                ('responses', 'creation_receipt', 'requires_store', 1),
                ('batches', 'creation_receipt', 'retention_seconds', 86399),
                ('evals', 'write_receipts', 'post_paths', []),
                ('application_state', 'stored_write_receipts', 'lookup_value', 1),
                ('application_state', 'stored_chat_creation_receipt', 'stream', 'none'),
                ('application_state', 'stored_chat_creation_retry', 'idempotency_key', False)):
            with self.subTest(section=section, item=item, field=field):
                current = self.project(self.prior)
                current[section][item][field] = changed
                with self.assertRaises(ledger.LedgerError):
                    self.project(current, reverse=True)
                del current[section][item]
                with self.assertRaises(ledger.LedgerError):
                    self.project(current, reverse=True)


class OutboundSipHistoryTests(unittest.TestCase):
    def test_outgoing_sip_requires_reviewed_durations_trunks_and_receipt(self):
        from tools.serve_recovery import profile_live_reuse as live
        contract = dict(sip_inbound_trunks='configured_file',
                        sip_outbound=live.OUTBOUND_SIP_CAPABILITY)
        receipt = {live.OUTBOUND_SIP_RECEIPT: 'a' * 64}
        for fields, evidence in (
                (contract, {}),
                (contract, {live.OUTBOUND_SIP_RECEIPT: 'invalid'}),
                (dict(contract, sip_inbound_trunks='automatic'), receipt),
                (dict(contract, sip_outbound=dict(live.OUTBOUND_SIP_CAPABILITY,
                                                 connected_timeout_seconds=3600)), receipt),
                (dict(sip_outbound=live.OUTBOUND_SIP_CAPABILITY), receipt),
                (contract, receipt)):
            with self.subTest(contract=fields, evidence=evidence), self.assertRaisesRegex(
                    ledger.LedgerError, 'outgoing SIP'):
                live.format_for(dict(live=fields), evidence)


class NativeVideoCodecMigrationTests(unittest.TestCase):
    def test_matroska_only_extends_current_video_containers(self):
        base = dict(profile='q4t-native-video-input-v1', input_type='input_file',
                    codecs=['h264', 'vp8', 'vp9', 'quicktime-raw-argb', 'hevc', 'av1'],
                    containers=['mp4', 'webm', 'mov'], decoder_compiled=True,
                    core_readiness_dependency=False, full_timeline_in_model=False)
        updated = dict(base, containers=[*base['containers'], 'mkv'])

        def contract(video, budget=12):
            return dict(file_inputs=dict(native_video=video, frame_budget=budget))

        previous, target = contract(base), contract(updated)
        self.assertTrue(migration.explicit_extension(previous, target))
        self.assertFalse(migration.explicit_extension(target, previous))
        self.assertFalse(migration.explicit_extension(previous, contract(updated, 13)))
        for change in (dict(codecs=base['codecs'][:-1]), dict(profile='other'), dict(input_type='url'),
                       dict(decoder_compiled=1), dict(core_readiness_dependency=True),
                       dict(full_timeline_in_model=True), dict(containers=['mp4', 'webm', 'mkv']),
                       dict(containers=updated['containers'] + ['mkv'])):
            with self.subTest(change=change):
                self.assertFalse(migration.explicit_extension(previous, contract(dict(updated, **change))))
        for change in (dict(codecs=['h264']), dict(profile='other'), dict(input_type='url')):
            with self.subTest(both=change):
                self.assertFalse(migration.explicit_extension(
                    contract(dict(base, **change)), contract(dict(updated, **change))))

    def test_native_video_codec_extension_preserves_the_qualified_file_policy(self):
        base = dict(profile='q4t-native-video-input-v1', input_type='input_file',
                    codecs=['h264', 'vp8', 'vp9', 'quicktime-raw-argb'],
                    containers=['mp4', 'webm'], decoder_compiled=True,
                    core_readiness_dependency=False)
        updated = dict(base, codecs=[*base['codecs'], 'hevc', 'av1'],
                       containers=[*base['containers'], 'mov'])
        def contract(video, budget=12):
            return dict(file_inputs=dict(native_video=video, frame_budget=budget))
        old, new = contract(base), contract(updated)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        for delta in ({'codecs': updated['codecs'][:-1]}, {'codecs': [*updated['codecs'], 'other']},
                      {'codecs': list(reversed(updated['codecs']))}, {'containers': ['webm', 'mov']},
                      {'containers': [*updated['containers'], 'mkv']}, {'decoder_compiled': 1},
                      {'core_readiness_dependency': True}, {'input_type': 'url'}):
            with self.subTest(delta=delta):
                self.assertFalse(migration.explicit_extension(old, contract(dict(updated, **delta))))
        self.assertFalse(migration.explicit_extension(old, contract(updated, budget=13)))
        self.assertFalse(migration.explicit_extension(contract(dict(base, profile='other')), new))


class MigrationTests(unittest.TestCase):
    def test_client_rate_headers_require_complete_explicit_policy_extension(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(profile='q4t-client-governance-v1', policy_versions=[1, 2],
                   window_seconds=60, preemption=False)
        headers = dict(dimensions=['requests', 'tokens'], fields=['limit', 'remaining', 'reset'],
                       unsettled_token_reset='omitted')
        new = dict(old, policy_versions=[1, 2, 3, 4], rate_limit_headers=headers,
                   managed_handoff='v3_plus_sealed_same_boot_restore')
        def contract(policy):
            return dict(client_governance=policy, tools=dict(validation=True))
        self.assertTrue(migration.explicit_extension(contract(old), contract(new)))
        self.assertFalse(migration.explicit_extension(contract(new), contract(old)))
        self.assertFalse(migration.explicit_extension({}, contract(new)))
        self.assertFalse(migration.explicit_extension(contract(old), dict(
            contract(new), tools=dict(validation=False))))
        for key, value in (
                ('profile', 'unknown'), ('policy_versions', [1, 2]),
                ('policy_versions', [True, 2, 3, 4]), ('policy_versions', [1, 3, 4]),
                ('managed_handoff', 'always'), ('rate_limit_headers', dict(headers, fields=['limit'])),
                ('window_seconds', 61), ('preemption', 0)):
            with self.subTest(key=key, value=value):
                bad = dict(new, **{key: value})
                self.assertFalse(live.client_rate_header_extension(old, bad))
                self.assertFalse(migration.explicit_extension(contract(old), contract(bad)))
        for key in ('managed_handoff', 'rate_limit_headers', 'policy_versions'):
            bad = new.copy()
            del bad[key]
            self.assertFalse(migration.explicit_extension(contract(old), contract(bad)))
        self.assertFalse(live.client_rate_header_extension(dict(old, policy_versions=[True, 2]), new))
        before = {k:copy.deepcopy(v['record']) for k,v in self.first.items()}
        for record in before.values():
            record['capabilities']['client_governance'] = old
        after = copy.deepcopy(before)
        for record in after.values():
            record['capabilities']['client_governance'] = new
        self.first = bind_records(self.old, before)
        self.second = bind_records(self.new, after)
        grant = self.extended_permit(self.new, self.second, allow_capability_extension=True)
        self.assertEqual(grant['format'], migration.EXTENSION_FORMAT)
        for options in ({}, dict(automatic=True, allow_capability_extension=True)):
            with self.assertRaisesRegex(ledger.LedgerError, 'application capabilities'):
                self.extended_permit(self.new, self.second, **options)

    def test_environment_templates_and_traces_require_a_complete_owned_handoff(self):
        from tools.serve_recovery import profile_live_reuse as live
        agents = dict(selector='responses_multi_agent=v1', default_max_concurrent_subagents=3,
                      shared_output_budget=True, agent_events=True,
                      actions=['spawn_agent','interrupt_agent','list_agents','send_message',
                               'followup_task','wait_agent'])
        old = dict(responses=dict(beta_query_selector='beta=true', multi_agent=agents),
                   agent_registration=live.REGISTRATION_CAPABILITY,
                   agent_sessions=live.OAUTH_SESSION, agent_vaults=live.VAULT_CAPABILITY)
        new = dict(old, agent_environment_templates=live.TEMPLATE_CAPABILITY,
                   agent_session_traces=live.SESSION_TRACE_CAPABILITY)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        self.assertEqual(live.format_for(new), live.ENVIRONMENT_RECORD)
        for field in ('agent_environment_templates', 'agent_session_traces'):
            missing = dict(new)
            del missing[field]
            with self.assertRaisesRegex(ValueError, "incomplete environment"):
                live.format_for(missing)
        for key, field, value in [('agent_environment_templates','default_network','enabled'),
                                  ('agent_session_traces','published_only',1)]:
            with self.assertRaisesRegex(ValueError, "incomplete environment"):
                live.format_for(dict(new, **{key:dict(new[key], **{field:value})}))

    def test_hosted_workspace_requires_complete_predecessor_and_exact_file_policy(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(agent_sessions=live.OAUTH_SESSION, agent_vaults=live.VAULT_CAPABILITY,
                   agent_environment_templates=live.TEMPLATE_CAPABILITY,
                   agent_session_traces=live.SESSION_TRACE_CAPABILITY)
        new = dict(old, agent_sessions=live.WORKSPACE_SESSION, agent_environments=live.WORKSPACE_CAPABILITY)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        for change in (dict(prewarm_seconds=0), dict(workspace_files=1), dict(network=['enabled'])):
            altered = dict(new, agent_environments=dict(new['agent_environments'], **change))
            self.assertFalse(migration.explicit_extension(old, altered))
            with self.assertRaises(ValueError):
                live.format_for(altered)

    def test_artifacts_extend_only_qualified_workspace_with_immutable_files(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(agent_sessions=live.WORKSPACE_SESSION, agent_environments=live.WORKSPACE_CAPABILITY)
        new = dict(old, agent_session_artifacts=live.ARTIFACT_CAPABILITY)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        self.assertFalse(migration.explicit_extension({}, new))
        for change in (dict(immutable=1), dict(source='/workspace/'), dict(operations=['list'])):
            altered = dict(new, agent_session_artifacts=dict(live.ARTIFACT_CAPABILITY, **change))
            self.assertFalse(migration.explicit_extension(old, altered))
            with self.assertRaises(ValueError):
                live.format_for(altered)

    def test_skill_workspace_migration_preserves_assistants_and_immutable_versions(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(translations=live.TRANSLATION_CAPABILITY, assistants=live.ASSISTANTS_CAPABILITY)
        target = dict(old, container_workspaces=live.SKILLS_CAPABILITY)
        self.assertTrue(migration.explicit_extension(old, target))
        with self.assertRaisesRegex(ValueError, "predecessor"):
            live.format_for(target)
        self.assertFalse(migration.explicit_extension(target, old))
        self.assertFalse(migration.explicit_extension({}, target))
        for change in (dict(skill_mount='latest'), dict(file_contents=1), dict(skills='/skills')):
            with self.subTest(change=change):
                bad = dict(target, container_workspaces=dict(live.SKILLS_CAPABILITY, **change))
                self.assertFalse(migration.explicit_extension(old, bad))
                with self.assertRaises(ValueError):
                    live.format_for(bad)

    def test_shared_environment_requires_issued_webhooks_and_exact_lifecycle(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(webhooks=live.WEBHOOK_CAPABILITY)
        new = dict(old, hosted_environment_lifecycle=live.HOSTED_LIFECYCLE_CAPABILITY)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension({}, new))
        for key, changed in dict(max_sessions=1, idle_seconds=600,
                                 checkpoint_seconds=3600, live_event_retention=0,
                                 shared_files=False, turn_scoped_resume=False,
                                 pending_tool_keeps_active=False).items():
            with self.subTest(field=key):
                bad = dict(new, hosted_environment_lifecycle={
                    **live.HOSTED_LIFECYCLE_CAPABILITY, key: changed})
                self.assertFalse(migration.explicit_extension(old, bad))
                with self.assertRaises(ValueError):
                    live.format_for(bad)

    def test_eval_extension_binds_grading_sources_and_retry_budget(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(chatkit=live.CHATKIT_CAPABILITY)
        new = dict(old, evals=live.EVAL_CAPABILITY)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        self.assertFalse(migration.explicit_extension({}, new))
        for field in live.EVAL_CAPABILITY:
            with self.subTest(field=field):
                bad = dict(live.EVAL_CAPABILITY)
                del bad[field]
                self.assertFalse(migration.explicit_extension(old, dict(new, evals=bad)))

    def test_cosine_preserves_the_previous_profile_envelope_as_an_opaque_value(self):
        from tools.serve_recovery import profile_live_reuse as live, profile_mcp_codec as codec
        history = dict(format=live.EVAL_FORMAT, previous=codec.pack({'prior': 'reviewed'}))
        metadata = dict(format=live.EVAL_RECORD, configuration={'seq': 1}, startup_memory={},
                        environment={}, engine={'binary_sha256': 'a' * 64}, ctimes={},
                        capabilities={}, added=['eval_embedding_grader'], live={'observed': 1})
        current = dict(format=live.COSINE_RECORD, capabilities={'eval_embedding_grader': {}},
                       identity={'model_assets': {}}, business={'live': {}},
                       reused_business=dict(format=live.COSINE_FORMAT,
                                            previous=codec.pack(metadata), history=history))
        recovered = live.previous_record(current)
        self.assertEqual(recovered['reused_business'], history)
        self.assertEqual(recovered['business']['live'], {'observed': 1})
        self.assertNotIn('eval_embedding_grader', recovered['capabilities'])
        for transformation in ('missing', 'ambiguous', 'wrong_version'):
            with self.subTest(transformation=transformation):
                wrong = copy.deepcopy(current)
                if transformation == 'missing':
                    del wrong['reused_business']['history']
                elif transformation == 'ambiguous':
                    wrong['reused_business']['previous'] = codec.pack(dict(metadata, reused_business=history))
                else:
                    wrong['reused_business']['history']['format'] = live.COSINE_FORMAT
                with self.assertRaises(ledger.LedgerError):
                    live.previous_record(wrong)

    def test_tool_history_extension_keeps_validation_and_issuer(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(project_safety=live.SAFETY_CAPABILITY,
                   tools=dict(execution='client', history=live.ISSUED_TOOL_HISTORY))
        new = dict(old, tools=dict(old['tools'], history=live.REPAIRED_TOOL_HISTORY))
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        self.assertFalse(migration.explicit_extension(dict(old, project_safety={}), new))
        self.assertFalse(migration.explicit_extension(old, dict(new, tools=dict(
            new['tools'], execution='server'))))
        for key, changed in [('arguments', 'any'), ('unidentified_arguments', 'any'),
                             ('non_mapping_text', 'executable'), ('legacy_shape_validation', 1)]:
            with self.subTest(field=key):
                history = dict(live.REPAIRED_TOOL_HISTORY, **{key: changed})
                self.assertFalse(migration.explicit_extension(old,
                    dict(new, tools=dict(old['tools'], history=history))))

    def test_tool_history_restore_recovers_prior_mapping_contract(self):
        from tools.serve_recovery import profile_live_reuse as live, profile_mcp_codec as codec
        history = dict(format=live.SAFETY_FORMAT, previous=codec.pack({'reviewed': 47}),
                       history=dict(format=live.COSINE_FORMAT, previous=codec.pack({'reviewed': 46})))
        metadata = dict(format=live.SAFETY_RECORD, configuration={}, startup_memory={},
                        environment={}, engine={}, ctimes={}, added=[], live={},
                        capabilities={'tools': {'history': live.ISSUED_TOOL_HISTORY}})
        current = dict(format=live.HISTORY_RECORD,
                       capabilities={'tools': {'history': live.REPAIRED_TOOL_HISTORY}},
                       identity={'model_assets': {}}, business={'live': {}},
                       reused_business=dict(format=live.HISTORY_FORMAT, history=history,
                                            previous=codec.pack(metadata)))
        recovered = live.previous_record(current)
        self.assertEqual(recovered['reused_business'], history)
        self.assertEqual(recovered['capabilities']['tools']['history'], live.ISSUED_TOOL_HISTORY)
        current['reused_business']['history'] = history['history']
        with self.assertRaises(ledger.LedgerError):
            live.previous_record(current)

    def test_project_safety_requires_reviewed_capacities_and_local_publication(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(evals=live.COSINE_EVALS, eval_embedding_grader=live.COSINE_GRADER)
        target = dict(old, project_safety=live.SAFETY_CAPABILITY)
        self.assertTrue(migration.explicit_extension(old, target))
        self.assertFalse(migration.explicit_extension(target, old))
        self.assertFalse(migration.explicit_extension({}, target))
        for key, changed in [('alerts', 1), ('cases', False), ('publication', 'public')]:
            with self.subTest(field=key):
                wrong = dict(live.SAFETY_CAPABILITY, **{key: changed})
                self.assertFalse(migration.explicit_extension(old, dict(target, project_safety=wrong)))

    def test_project_safety_reconstructs_both_older_history_envelopes(self):
        from tools.serve_recovery import profile_live_reuse as live, profile_mcp_codec as codec
        history = dict(format=live.COSINE_FORMAT, previous=codec.pack({'reviewed': 46}),
                       history=dict(format=live.EVAL_FORMAT, previous=codec.pack({'reviewed': 45})))
        metadata = dict(format=live.COSINE_RECORD, configuration={}, startup_memory={}, environment={},
                        engine={'binary_sha256': 'a' * 64}, ctimes={}, capabilities={},
                        added=['project_safety'], live={'checked': True})
        current = dict(format=live.SAFETY_RECORD, capabilities={'project_safety': live.SAFETY_CAPABILITY},
                       identity={'model_assets': {}}, business={'live': {}},
                       reused_business=dict(format=live.SAFETY_FORMAT, history=history, previous=codec.pack(metadata)))
        prior = live.previous_record(current)
        self.assertEqual(prior['reused_business'], history)
        self.assertNotIn('project_safety', prior['capabilities'])
        for replacement in (history['history'], dict(format=live.COSINE_FORMAT, previous=history['previous'])):
            with self.subTest(history_format=replacement['format']):
                current['reused_business']['history'] = replacement
                with self.assertRaises(ledger.LedgerError):
                    live.previous_record(current)

    def test_registered_mcp_preserves_chatkit_and_requires_named_credentials(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(chatkit=live.composer_capability(dict(transcriptions=dict(configured=True))))
        new = dict(chatkit=dict(old['chatkit'], workflow_mcp=live.WORKFLOW_MCP))
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        for field in live.WORKFLOW_MCP:
            changed = dict(live.WORKFLOW_MCP, **{field: 'changed'})
            self.assertFalse(migration.explicit_extension(
                old, dict(chatkit=dict(new['chatkit'], workflow_mcp=changed))))
        self.assertFalse(migration.explicit_extension(
            old, dict(chatkit=dict(new['chatkit'], thread_history=False))))

    def test_program_tools_require_both_registered_surfaces_and_exact_children(self):
        from tools.serve_recovery import profile_live_reuse as live
        previous = ['function', 'mcp', 'tool_search', 'web_search', 'automations']
        program = 'programmatic_tool_calling'
        old = dict(chatkit=dict(grant_scope='project_user_workflow', workflow_mcp=live.WORKFLOW_MCP),
                   agent_sessions=dict(tool_types=previous, stream=True))
        browser = dict(old['chatkit'], workflow_programmatic_tools=dict(
            tool_choice_id=program, children=['function', 'mcp']))
        sessions = dict(old['agent_sessions'], tool_types=previous + [program])
        target = dict(chatkit=browser, agent_sessions=sessions)
        self.assertTrue(migration.explicit_extension(old, target))
        self.assertFalse(migration.explicit_extension(target, old))
        for wrong in (dict(old, chatkit=browser), dict(old, agent_sessions=sessions),
                      dict(target, agent_sessions=dict(sessions, stream=False)),
                      dict(target, chatkit=dict(browser, grant_scope='different')),
                      dict(target, chatkit=dict(browser, workflow_programmatic_tools=dict(
                          tool_choice_id=program, children=['function', 'mcp', 'shell'])))):
            self.assertFalse(migration.explicit_extension(old, wrong))

    def test_reserved_documents_preserve_direct_upload_feedback_and_metrics(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(chatkit=live.FEEDBACK_CHATKIT, evals=live.METEOR_EVALS)
        target = dict(old, chatkit=live.UPLOAD_CHATKIT)
        self.assertTrue(migration.explicit_extension(old, target))
        self.assertFalse(migration.explicit_extension(target, old))
        for field in ('item_feedback', 'entity_mentions', 'direct_document_upload', 'two_phase_document_upload'):
            bad = dict(live.UPLOAD_CHATKIT, **{field: False})
            self.assertFalse(migration.explicit_extension(old, dict(target, chatkit=bad)))
        self.assertFalse(migration.explicit_extension(dict(old,chatkit=live.CHATKIT_CAPABILITY),target))

    def test_feedback_requires_both_browser_contracts_and_the_issued_metrics(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(chatkit=live.CHATKIT_CAPABILITY, evals=live.METEOR_EVALS)
        new = dict(old, chatkit=live.FEEDBACK_CHATKIT)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        for key in ('item_feedback', 'entity_mentions', 'direct_document_upload'):
            self.assertFalse(migration.explicit_extension(
                old, dict(new, chatkit=dict(live.FEEDBACK_CHATKIT, **{key: False}))))
        self.assertFalse(migration.explicit_extension(dict(old, evals=live.COSINE_EVALS), new))

    def test_meteor_preserves_the_issued_grader_and_tool_history(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(evals=live.COSINE_EVALS, tools={'history': live.REPAIRED_TOOL_HISTORY})
        new = dict(old, evals=live.METEOR_EVALS)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        for metrics in [['meteor'], [*live.METEOR_EVALS['text_similarity'], 'other']]:
            self.assertFalse(migration.explicit_extension(
                old, dict(new, evals=dict(live.METEOR_EVALS, text_similarity=metrics))))
        self.assertFalse(migration.explicit_extension(
            old, dict(new, evals=dict(live.METEOR_EVALS, row_checkpoints=False))))
        self.assertFalse(migration.explicit_extension(
            dict(old, tools={'history': live.ISSUED_TOOL_HISTORY}), new))

    def test_trained_cosine_migration_requires_the_exact_model_and_metrics(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(evals=live.EVAL_CAPABILITY, vector_stores={'native_embedding_configured': True})
        target = dict(old, evals=live.COSINE_EVALS, eval_embedding_grader=live.COSINE_GRADER)
        self.assertTrue(migration.explicit_extension(old, target))
        self.assertFalse(migration.explicit_extension(target, old))
        for key, bad in [('model', 'other'), ('range', [-1, 1]), ('configured', False),
                         ('dimensions', 256), ('metric', 'dot')]:
            with self.subTest(key=key):
                self.assertFalse(migration.explicit_extension(old,
                    dict(target, eval_embedding_grader=dict(live.COSINE_GRADER, **{key: bad}))))
        self.assertFalse(migration.explicit_extension(old, dict(target, evals=live.EVAL_CAPABILITY)))
        self.assertFalse(migration.explicit_extension(old,
            dict(target, vector_stores={'native_embedding_configured': False})))

    def test_chatkit_extension_preserves_issuer_history_and_files(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(hosted_environment_preparation=live.PREPARATION_CAPABILITY)
        new = dict(old, chatkit=live.CHATKIT_CAPABILITY)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        self.assertFalse(migration.explicit_extension({}, new))
        for field in live.CHATKIT_CAPABILITY:
            with self.subTest(field=field):
                altered = dict(live.CHATKIT_CAPABILITY)
                del altered[field]
                self.assertFalse(migration.explicit_extension(old, dict(new, chatkit=altered)))

    def test_preparation_extension_preserves_source_lifetime_and_isolation(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(hosted_environment_lifecycle=live.HOSTED_LIFECYCLE_CAPABILITY)
        new = dict(old, hosted_environment_preparation=live.PREPARATION_CAPABILITY)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        self.assertFalse(migration.explicit_extension({}, new))
        for field, invalid in dict(min_file_entries=1, max_files=100, source_pin_seconds=0,
                                   worker_jobs=2, tenant_rotation=False, pending_attachment=False,
                                   session_failure_events=False, synchronous_fallback=False,
                                   core_readiness_dependency=True).items():
            with self.subTest(field=field):
                candidate = dict(new, hosted_environment_preparation={
                    **live.PREPARATION_CAPABILITY, field: invalid})
                self.assertFalse(migration.explicit_extension(old, candidate))
                with self.assertRaises(ValueError):
                    live.format_for(candidate)

    def test_webhook_extension_preserves_retry_and_deployment_boundaries(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(agent_automations=live.AUTOMATION_CAPABILITY)
        new = dict(old,webhooks=live.WEBHOOK_CAPABILITY)
        self.assertTrue(migration.explicit_extension(old,new))
        self.assertFalse(migration.explicit_extension(new,old))
        self.assertFalse(migration.explicit_extension({},new))
        for change in (dict(https_only=False),dict(request_override=True),
                       dict(delivery='exactly_once'),dict(max_retry_seconds=0)):
            with self.subTest(change=change):
                candidate = dict(new,webhooks=dict(live.WEBHOOK_CAPABILITY,**change))
                self.assertFalse(migration.explicit_extension(old,candidate))
                with self.assertRaises(ValueError):
                    live.format_for(candidate)

    def test_automation_requires_both_owned_tool_and_qualified_translation(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(agent_sessions=live.MANAGED_TOOL_SESSION,
                   realtime={'translations':live.TRANSLATOR_CAPABILITY})
        new = dict(old, agent_sessions=live.automation_session(),
                   agent_automations=live.AUTOMATION_CAPABILITY)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        self.assertFalse(migration.explicit_extension(dict(old,realtime={}),new))
        self.assertFalse(migration.explicit_extension(old,dict(new,agent_sessions=old['agent_sessions'])))
        for change in (dict(session_scope='tenant'),dict(manual_invocations=1),
                       dict(tool_receipt='deferred'),dict(schedules=['once'])):
            with self.subTest(change=change):
                wrong = dict(new, agent_automations=dict(live.AUTOMATION_CAPABILITY, **change))
                self.assertFalse(migration.explicit_extension(old,wrong))
                with self.assertRaises(ValueError):
                    live.format_for(wrong)

    def test_translation_transport_extension_preserves_scope_and_media(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(realtime={'websocket':'/v1/realtime'}, hosted_python=live.CODE_CAPABILITY)
        target = dict(old, realtime=dict(old['realtime'], translations=live.TRANSLATOR_CAPABILITY))
        self.assertTrue(migration.explicit_extension(old, target))
        self.assertFalse(migration.explicit_extension(dict(realtime=old['realtime']), target))
        for change in (dict(calls='/v1/realtime/calls'), dict(data_channel='required'),
                       dict(webrtc_output='text'), dict(requires=['text_model'])):
            altered = dict(target, realtime=dict(old['realtime'],
                translations=dict(live.TRANSLATOR_CAPABILITY, **change)))
            self.assertFalse(migration.explicit_extension(old, altered))
            with self.assertRaises(ValueError):
                live.format_for(altered)

    def test_interpreter_output_discovery_requires_qualified_hosted_python(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(hosted_python=dict(live.CODE_CAPABILITY),
                   responses=dict(output_items=['message']))
        target = dict(old, responses=dict(output_items=['message', 'code_interpreter_call']))
        before = migration.semantic_capabilities(old)
        after = migration.semantic_capabilities(target)
        self.assertTrue(migration.explicit_extension(before, after))
        self.assertFalse(migration.explicit_extension(after, before))
        for invalid in (None, {}, dict(live.CODE_CAPABILITY, network='enabled'),
                        dict(live.CODE_CAPABILITY, responses_citations=1)):
            with self.subTest(invalid=invalid):
                bad = dict(target, hosted_python=invalid)
                if invalid is None:
                    del bad['hosted_python']
                with self.assertRaisesRegex(ValueError, 'qualified hosted Python contract'):
                    migration.semantic_capabilities(bad)

    def test_multi_agent_output_discovery_is_scoped_to_the_beta_selector(self):
        from tools.serve_recovery import profile_live_reuse as live
        legacy = dict(selector='responses_multi_agent=v1', default_max_concurrent_subagents=3,
                      shared_output_budget=True, agent_events=True, actions=['spawn_agent',
                      'interrupt_agent', 'list_agents', 'send_message', 'followup_task', 'wait_agent'])
        items = ['multi_agent_call', 'multi_agent_call_output']
        old = dict(beta_query_selector='beta=true', multi_agent=legacy, output_items=['message'])
        new = dict(old, multi_agent=dict(legacy, output_items=items))
        before = migration.semantic_capabilities(dict(responses=old))
        after = migration.semantic_capabilities(dict(responses=new))
        self.assertEqual(live.format_for(dict(responses=old)), live.AGENT_RECORD_FORMAT)
        self.assertEqual(live.format_for(dict(responses=new)), live.AGENT_RECORD_FORMAT)
        self.assertTrue(migration.explicit_extension(before, after))
        self.assertFalse(migration.explicit_extension(after, before))
        self.assertTrue(live.valid_multi_agent(legacy))
        self.assertTrue(live.valid_multi_agent(dict(legacy, output_items=items[::-1])))
        for response in (dict(new, beta_query_selector=''), dict(new, output_items=items),
                         dict(new, multi_agent=dict(legacy, output_items=items*2)),
                         dict(new, multi_agent=dict(legacy, output_items=items[:1])),
                         dict(new, multi_agent=dict(new['multi_agent'], agent_events=1))):
            with self.subTest(response=response), self.assertRaises(ValueError):
                migration.semantic_capabilities(dict(responses=response))

    def test_interpreter_extension_preserves_workspace_and_runtime_limits(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(container_workspaces=live.SKILLS_CAPABILITY)
        target = dict(old, hosted_python=dict(live.CODE_CAPABILITY))
        self.assertTrue(migration.explicit_extension(old, target))
        self.assertFalse(migration.explicit_extension({}, target))
        self.assertFalse(migration.explicit_extension(target, old))
        for change in (dict(network='enabled'), dict(file_limit=True),
                       dict(assistant_output_files=False), dict(workspace_bytes=0)):
            with self.subTest(change=change):
                bad = dict(target, hosted_python=dict(live.CODE_CAPABILITY, **change))
                self.assertFalse(migration.explicit_extension(old, bad))
                with self.assertRaises(ValueError):
                    live.format_for(bad)

    def test_assistants_extension_requires_all_run_endpoints_and_predecessor(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(translations=live.TRANSLATION_CAPABILITY)
        new = dict(old, assistants=live.ASSISTANTS_CAPABILITY)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension({}, new))
        self.assertFalse(migration.explicit_extension(new, old))
        for change in (dict(run_steps=1), dict(submit_tool_outputs=False), dict(threads='/threads')):
            altered = dict(old, assistants=dict(live.ASSISTANTS_CAPABILITY, **change))
            self.assertFalse(migration.explicit_extension(old, altered))
            with self.assertRaises(ValueError):
                live.format_for(altered)

    def test_translation_extension_checks_formats_backend_and_enabled_type(self):
        from tools.serve_recovery import profile_live_reuse as live
        candidate = dict(translations=live.TRANSLATION_CAPABILITY)
        self.assertTrue(migration.explicit_extension({}, candidate))
        self.assertFalse(migration.explicit_extension(candidate, {}))
        for change in (dict(configured=1), dict(backend='asr_only'), dict(formats=['json']),
                       dict(language='source'), dict(subtitles_require='')):
            altered = dict(translations=dict(live.TRANSLATION_CAPABILITY, **change))
            with self.subTest(change=change):
                self.assertFalse(migration.explicit_extension({}, altered))
                with self.assertRaises(ValueError):
                    live.format_for(altered)

    def test_managed_subagent_requires_owned_history_and_complete_lifecycle(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(agent_sessions=live.MANAGED_TOOL_SESSION, agent_session_artifacts=live.ARTIFACT_CAPABILITY)
        new = dict(old, agent_session_subagents=live.SUBAGENT_CAPABILITY)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        for key in old:
            self.assertFalse(migration.explicit_extension({k:v for k,v in old.items() if k != key}, new))
        for change in (dict(session_memory=1), dict(turn_events=False), dict(lifecycle=['create']),
                       dict(reads=['list']), dict(selector='none')):
            altered = dict(new, agent_session_subagents=dict(live.SUBAGENT_CAPABILITY, **change))
            self.assertFalse(migration.explicit_extension(old, altered))
            with self.assertRaises(ValueError):
                live.format_for(altered)

    def test_managed_tool_handoff_preserves_artifacts_and_hosted_workspace(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(agent_sessions=live.WORKSPACE_SESSION, agent_environments=live.WORKSPACE_CAPABILITY,
                   agent_session_artifacts=live.ARTIFACT_CAPABILITY)
        new = dict(old, agent_sessions=live.MANAGED_TOOL_SESSION)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        for key in ('agent_environments', 'agent_session_artifacts'):
            self.assertFalse(migration.explicit_extension({k:v for k,v in old.items() if k != key}, new))
        for change in (dict(time_awareness='once'), dict(tool_types=['function','web_search']),
                       dict(idempotent_input_events=1)):
            altered = dict(new, agent_sessions=dict(new['agent_sessions'], **change))
            self.assertFalse(migration.explicit_extension(old, altered))
            with self.assertRaises(ValueError):
                live.format_for(altered)

    def test_vault_oauth_adds_only_renewal_to_qualified_mcp_authority(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(agent_sessions=live.VAULT_SESSION, agent_vaults=live.VAULT_CAPABILITY, storage='owned')
        new = dict(old, agent_sessions=live.OAUTH_SESSION)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        for change in (dict(storage='shared'), dict(agent_sessions=dict(live.OAUTH_SESSION, cancel_turn=1)),
                       dict(agent_vaults=dict(live.VAULT_CAPABILITY, lifecycle='delete'))):
            with self.subTest(change=change):
                self.assertFalse(migration.explicit_extension(old, dict(new, **change)))

    def test_agent_vault_extends_only_the_qualified_function_session(self):
        from tools.serve_recovery import profile_live_reuse as live
        old = dict(agent_sessions=live.SESSION_CAPABILITY)
        new = dict(agent_sessions=live.VAULT_SESSION, agent_vaults=live.VAULT_CAPABILITY)
        self.assertTrue(migration.explicit_extension(old, new))
        self.assertFalse(migration.explicit_extension(new, old))
        for change in (dict(tool_types=['mcp']), dict(cancel_turn=False),
                       dict(storage='shared')):
            with self.subTest(change=change):
                altered = dict(new, agent_sessions=dict(live.VAULT_SESSION, **change))
                self.assertFalse(migration.explicit_extension(old, altered))
        modified = dict(new, agent_vaults=dict(live.VAULT_CAPABILITY,
                        credentials=dict(live.VAULT_CAPABILITY['credentials'], write_only=1)))
        self.assertFalse(migration.explicit_extension(old, modified))

    def setUp(self):
        self.fixture = test_native_bundle.BundleTests(); self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        _, self.old, records = test_profile_integration.evidence_files(self.fixture)
        self.first = bind_records(self.old, records)
        self.new = copy.deepcopy(self.old)
        self.new['identity'].update(binary_sha256='b'*64, protocol_sha256='d'*64)
        self.second = bind_records(self.new, copy.deepcopy(records))
        self.config = copy.deepcopy(policy.DEFAULTS)
        self.boot = str(uuid.uuid4())
        self.initial = policy.initial(self.old, self.stamp(0), self.config)
        self.pending = policy.prepare(self.initial, 'light', 'sustained_memory_pressure',
                                      str(uuid.uuid4()), 7, self.stamp(1))

    def stamp(self, second, boot=None):
        return ledger.Stamp(boot or self.boot, second*ledger.SECOND)

    def permit(self, config=None, automatic=False):
        return migration.permit(self.old,self.new,self.first,self.second,self.config,
                                self.config if config is None else config,automatic=automatic)

    def extension(self, mutate=None, *, capacity=False):
        new = copy.deepcopy(self.new)
        if capacity:
            new['profiles'] = profile_contract.profiles(dict(
                new['profiles']['primary'], max_tokens=512))
        records = {name:copy.deepcopy(row['record']) for name,row in self.second.items()}
        for name, record in records.items():
            record['capabilities']['chat']['refusal_output'] = dict(
                profile='q4t-refusal-v1', chat_json=True, chat_sse=True)
            record['capabilities']['template'].update(
                message_profile='qwen3.8-openai-v4', renderer_source_sha256='e'*64)
            if capacity:
                from tools.serve_service import supervisor
                record['configuration'].update(supervisor.expected_configuration(
                    new['profiles'][name]))
                record['configuration']['default_output_tokens'] = 512
            if mutate:
                mutate(record['capabilities'])
        return new, bind_records(new, records)

    def extended_permit(self, new, evidence, **kwargs):
        return migration.permit(self.old, new, self.first, evidence,
            self.config, self.config, **kwargs)

    def computer_extension(self):
        before = {n: copy.deepcopy(row['record']) for n, row in self.first.items()}
        for row in before.values():
            row['capabilities'].setdefault('responses', {})['output_items'] = [
                'message', 'function_call', 'custom_tool_call']
        self.first = bind_records(self.old, before)
        after = copy.deepcopy(before)
        for row in after.values():
            response = row['capabilities']['responses']
            response['output_items'].append('computer_call')
            response['computer'] = dict(executor='client', automatic_execution=False,
                                        variants=['computer', 'computer_use_preview'],
                                        result_item='computer_call_output')
        return after

    def test_computer_extension_requires_explicit_upgrade_and_equal_recovery(self):
        after = self.computer_extension()
        evidence = bind_records(self.new, after)
        original = copy.deepcopy((self.first, evidence))
        for flags in ({}, dict(automatic=True, allow_capability_extension=True)):
            with self.assertRaisesRegex(ValueError, 'application capabilities'):
                self.extended_permit(self.new, evidence, **flags)
        grant = self.extended_permit(self.new, evidence, allow_capability_extension=True)
        self.assertEqual(grant['format'], migration.EXTENSION_FORMAT)
        self.assertEqual((self.first, evidence), original)
        for flags in (dict(allow_capability_extension=True), dict(automatic=True)):
            with self.assertRaisesRegex(ValueError, 'application capabilities'):
                migration.permit(self.new, self.old, evidence, self.first,
                                 self.config, self.config, **flags)
        same = copy.deepcopy(after)
        for row in same.values():
            row['capabilities']['responses']['output_items'].reverse()
        previous = bind_records(self.old, same)
        self.assertTrue(migration.permit(self.old, self.new, previous, evidence,
                                         self.config, self.config, automatic=True)['automatic'])

    def test_computer_output_and_client_declaration_are_indivisible(self):
        caps = self.computer_extension()['primary']['capabilities']
        migration.semantic_capabilities(caps)
        for mutate in (
                lambda r: r.pop('computer'),
                lambda r: r.pop('output_items'),
                lambda r: r['output_items'].remove('computer_call'),
                lambda r: r['output_items'].append('computer_call'),
                lambda r: r.update(computer=None),
                lambda r: r['computer'].update(executor='server'),
                lambda r: r['computer'].update(automatic_execution=True),
                lambda r: r['computer'].update(automatic_execution=0),
                lambda r: r['computer'].pop('automatic_execution'),
                lambda r: r['computer'].update(result_item='function_call_output'),
                lambda r: r['computer'].update(variants=['computer']),
                lambda r: r['computer'].update(variants=['computer', 'computer']),
                lambda r: r['computer'].update(variants=['computer_use_preview', 'computer']),
                lambda r: r['computer'].update(hosted=True)):
            invalid = copy.deepcopy(caps)
            mutate(invalid['responses'])
            with self.subTest(mutate=mutate), self.assertRaises(ledger.LedgerError):
                migration.semantic_capabilities(invalid)

    def search_extension(self):
        previous = {n:copy.deepcopy(row['record']) for n,row in self.first.items()}
        for record in previous.values():
            record['capabilities'].setdefault('responses', {})['output_items'] = [
                'message', 'reasoning', 'function_call', 'custom_tool_call', 'compaction']
        self.first = bind_records(self.old, previous)
        target = copy.deepcopy(previous)
        for record in target.values():
            response = record['capabilities']['responses']
            response['output_items'].append('file_search_call')
            response['file_search'] = dict(profile='q4t-file-search-v1', implemented=True,
                                           enabled=True, shared_output_budget=True)
        return target, bind_records(self.new, target)

    def test_search_output_extension_requires_explicit_upgrade_and_preserves_original(self):
        _, evidence = self.search_extension()
        original = copy.deepcopy((self.first, evidence))
        with self.assertRaisesRegex(ValueError, 'application capabilities'):
            self.extended_permit(self.new, evidence)
        with self.assertRaisesRegex(ValueError, 'application capabilities'):
            self.extended_permit(self.new, evidence, automatic=True,
                                 allow_capability_extension=True)
        grant = self.extended_permit(self.new, evidence, allow_capability_extension=True)
        self.assertEqual(grant['format'], migration.EXTENSION_FORMAT)
        self.assertEqual((self.first, evidence), original)
        with self.assertRaisesRegex(ValueError, 'application capabilities'):
            migration.permit(self.new, self.old, evidence, self.first, self.config,
                             self.config, allow_capability_extension=True)

    def test_beta_selector_requires_explicit_upgrade_and_blocks_automatic_loss(self):
        records = {name: copy.deepcopy(row['record']) for name, row in self.second.items()}
        for row in records.values():
            row['capabilities'].setdefault('responses', {})['beta_query_selector'] = 'beta=true'
        qualified = bind_records(self.new, records)
        grant = self.extended_permit(self.new, qualified, allow_capability_extension=True)
        self.assertEqual(grant['format'], migration.EXTENSION_FORMAT)
        with self.assertRaisesRegex(ValueError, 'application capabilities'):
            migration.permit(self.new, self.old, qualified, self.first, self.config,
                             self.config, automatic=True, allow_capability_extension=True)

    def test_search_output_enum_rejects_unknown_duplicate_type_and_missing_implementation(self):
        records, _ = self.search_extension()
        valid = records['primary']['capabilities']
        mutations = [
            lambda r:r['output_items'].append('web_search_call'),
            lambda r:r['output_items'].append('file_search_call'),
            lambda r:r['output_items'].append(True),
            lambda r:r.update(output_items={'file_search_call':True}),
            lambda r:r.pop('file_search'),
            lambda r:r['file_search'].update(implemented=False),
            lambda r:r['file_search'].update(implemented=1),
            lambda r:r['file_search'].update(profile='unknown')]
        for mutation in mutations:
            value = copy.deepcopy(valid)
            mutation(value['responses'])
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                migration.semantic_capabilities(value)

    def test_explicit_parallel_legacy_upgrade_preserves_serial_defaults(self):
        serial = dict(profile='q4t-legacy-functions-v1', definitions='functions',
                      selection='function_call', history_result_role='function',
                      parallel=False, stream='incremental', execution='client')
        parallel = dict(serial, parallel=True, parallel_default=False,
                        parallel_response='tool_calls', parallel_result_role='tool')

        def chat(tools, **extra):
            return dict(chat=dict(legacy_tools=tools, **extra))

        for key, value in (('parallel', 1), ('parallel_default', 0),
                           ('parallel_default', True), ('parallel_response', 'function_call'),
                           ('parallel_result_role', 'function'), ('stream', 'buffered'),
                           ('execution', 'server'), ('unreviewed', False)):
            with self.subTest(key=key, value=value):
                other = dict(parallel, **{key: value})
                self.assertFalse(migration.explicit_extension(chat(serial), chat(other)))
        self.assertFalse(migration.explicit_extension(chat(serial), chat(parallel, more=True)))
        self.assertFalse(migration.explicit_extension(chat(dict(serial, parallel=0)), chat(parallel)))
        self.assertFalse(migration.explicit_extension(chat(serial), chat(dict(serial, parallel=True))))
        self.assertFalse(migration.explicit_extension(chat(parallel), chat(serial)))
        self.assertTrue(migration.explicit_extension(chat(serial), chat(parallel)))

        def observations(registry, records, tools):
            reg = copy.deepcopy(registry)
            values = {name: copy.deepcopy(row['record']) for name, row in records.items()}
            for record in values.values():
                record['capabilities'].setdefault('chat', {})['legacy_tools'] = tools
            return reg, bind_records(reg, values)

        old, first = observations(self.old, self.first, serial)
        new, second = observations(self.new, self.second, parallel)
        args = old, new, first, second, self.config, self.config
        grant = migration.permit(*args, allow_capability_extension=True)
        self.assertEqual(grant['format'], migration.EXTENSION_FORMAT)
        self.assertFalse(grant['automatic'])
        with self.assertRaises(ValueError):
            migration.permit(*args)
        with self.assertRaises(ValueError):
            migration.permit(*args, automatic=True, allow_capability_extension=True)
        for automatic in (False, True):
            with self.assertRaises(ValueError):
                migration.permit(new, old, second, first, self.config, self.config,
                                 automatic=automatic, allow_capability_extension=True)

    def test_empty_model_aliases_preserve_the_previous_recovery_contract(self):
        def declared(aliases):
            registry = copy.deepcopy(self.new)
            records = {name: copy.deepcopy(row['record']) for name, row in self.second.items()}
            for record in records.values():
                record['capabilities']['model_aliases'] = aliases
            return registry, bind_records(registry, records)

        def automatic(old, new):
            return migration.permit(old[0], new[0], old[1], new[1],
                                    self.config, self.config, automatic=True)

        original = (self.old, self.first)
        empty = declared([])
        snapshot = copy.deepcopy(empty)
        for source, target in ((original, empty), (empty, original)):
            grant = automatic(source, target)
            self.assertEqual(grant['format'], migration.FORMAT)
            migration.validate(grant)
        self.assertEqual(empty, snapshot)
        for aliases in (None, '', False, {}, ['chat']):
            other = declared(aliases)
            for source, target in ((original, other), (other, original)):
                with self.subTest(aliases=aliases), self.assertRaises(ValueError):
                    automatic(source, target)
        for aliases in (['chat2'], ['chat', 'chat2']):
            with self.subTest(aliases=aliases), self.assertRaises(ValueError):
                automatic(declared(['chat']), declared(aliases))

    def test_same_search_capabilities_can_recover_but_other_arrays_stay_exact(self):
        records, evidence = self.search_extension()
        old = copy.deepcopy(self.old)
        same = bind_records(old, copy.deepcopy(records))
        grant = migration.permit(old, self.new, same, evidence, self.config,
                                 self.config, automatic=True)
        self.assertEqual(grant['format'], migration.FORMAT)
        changed = copy.deepcopy(records)
        for record in changed.values():
            record['capabilities']['template']['roles'].append('new_role')
        altered = bind_records(self.new, changed)
        with self.assertRaisesRegex(ValueError, 'application capabilities'):
            migration.permit(old, self.new, same, altered, self.config,
                             self.config, allow_capability_extension=True)

    def discovery_extension(self):
        records, _ = self.search_extension()
        self.first = bind_records(self.old, copy.deepcopy(records))
        target = copy.deepcopy(records)
        for record in target.values():
            response = record['capabilities']['responses']
            response['output_items'].extend(('tool_search_call', 'tool_search_output'))
            response['tool_discovery'] = dict(profile='q4t-tool-discovery-v1',
                defer_loading=True, server_paths=True, client_search=True,
                additional_tools=True, definitions='ordered_history')
        return target, bind_records(self.new, target)

    def test_discovery_extension_requires_deployment_and_rejects_feature_loss(self):
        _, evidence = self.discovery_extension()
        original = copy.deepcopy((self.first, evidence))
        for automatic in (False, True):
            with self.subTest(automatic=automatic), self.assertRaisesRegex(
                    ValueError, 'application capabilities'):
                self.extended_permit(self.new, evidence, automatic=automatic)
        grant = self.extended_permit(self.new, evidence,
                                     allow_capability_extension=True)
        self.assertEqual(grant['format'], migration.EXTENSION_FORMAT)
        with self.assertRaisesRegex(ValueError, 'application capabilities'):
            migration.permit(self.new, self.old, evidence, self.first,
                self.config, self.config, allow_capability_extension=True)
        self.assertEqual((self.first, evidence), original)

    def test_discovery_recovery_keeps_contract_and_pending_history(self):
        records, evidence = self.discovery_extension()
        same = bind_records(self.old, copy.deepcopy(records))
        initial = policy.initial(self.old, self.stamp(0), self.config)
        pending = policy.prepare(initial, 'light', 'sustained_memory_pressure',
                                 str(uuid.uuid4()), 7, self.stamp(1))
        for record in records.values():
            record['capabilities']['responses']['output_items'].reverse()
        reordered = bind_records(self.new, records)
        grant = migration.permit(self.old, self.new, same, reordered,
                                 self.config, self.config, automatic=True)
        self.assertEqual(grant['format'], migration.FORMAT)
        value = migration.candidate(pending, grant, self.stamp(999999))
        for key in ('history', 'pending', 'not_before_ns', 'selected', 'profiles',
                    'completed_generation', 'light_since_ns'):
            self.assertEqual(value[key], pending[key])
        self.assertEqual(value['clock']['logical_ns'], pending['clock']['logical_ns'])

    def test_discovery_outputs_require_paired_items_and_actual_profile(self):
        records, _ = self.discovery_extension()
        valid = records['primary']['capabilities']
        normalized = migration.semantic_capabilities(valid)
        self.assertTrue(normalized['responses']['output_items']['tool_search_call'])
        mutations = [
            lambda r:r['output_items'].remove('tool_search_output'),
            lambda r:r['output_items'].remove('tool_search_call'),
            lambda r:r['output_items'].append('tool_search_output'),
            lambda r:r.pop('tool_discovery'),
            lambda r:r.update(tool_discovery=True),
            lambda r:r['tool_discovery'].update(profile='unknown'),
            lambda r:r['tool_discovery'].update(definitions='header'),
            lambda r:r['tool_discovery'].update(server_paths=1),
            lambda r:r['tool_discovery'].update(client_search=False),
            lambda r:r['tool_discovery'].update(defer_loading=False),
            lambda r:r['tool_discovery'].pop('additional_tools')]
        for mutation in mutations:
            value = copy.deepcopy(valid)
            mutation(value['responses'])
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                migration.semantic_capabilities(value)

    def test_feature_extension_requires_explicit_deployment_and_cannot_be_automatic(self):
        new, evidence = self.extension()
        with self.assertRaisesRegex(ValueError, 'application capabilities'):
            self.extended_permit(new, evidence)
        with self.assertRaisesRegex(ValueError, 'application capabilities'):
            self.extended_permit(new, evidence, automatic=True,
                                 allow_capability_extension=True)
        grant = self.extended_permit(new, evidence, allow_capability_extension=True)
        self.assertEqual(grant['format'], migration.EXTENSION_FORMAT)
        self.assertEqual(grant['target_capabilities_sha256'], ledger.digest(
            migration.observations(new, evidence)))
        with self.assertRaisesRegex(ValueError, 'application capabilities'):
            migration.permit(new, self.old, evidence, self.first, self.config,
                self.config, allow_capability_extension=True)

    def test_extension_keeps_pending_work_budget_and_original_capability_evidence(self):
        new, evidence = self.extension()
        original = copy.deepcopy((self.old, self.first, self.pending))
        grant = self.extended_permit(new, evidence, allow_capability_extension=True)
        value = migration.candidate(self.pending, grant, self.stamp(999999))
        for key in ('history','pending','not_before_ns','selected','profiles',
                    'completed_generation','light_since_ns'):
            self.assertEqual(value[key], self.pending[key])
        self.assertEqual(value['clock']['logical_ns'], self.pending['clock']['logical_ns'])
        self.assertEqual((self.old,self.first,self.pending), original)
        with self.assertRaises(ValueError):
            policy.transition(self.pending, value)
        migration.AuthorizedContract(grant).transition(self.pending, value)
        for bad in (dict(grant, automatic=True), dict(grant, target_capabilities_sha256='x'),
                    dict(grant, target_capabilities_sha256=grant['capabilities_sha256'])):
            with self.assertRaises(ValueError):
                migration.validate(bad)
        damaged = copy.deepcopy(evidence)
        damaged['light']['record']['capabilities']['chat']['refusal_output']['chat_sse'] = False
        with self.assertRaises(ValueError):
            self.extended_permit(new, damaged, allow_capability_extension=True)

    def test_new_feature_cannot_hide_existing_media_tools_embeddings_or_type_loss(self):
        for mutate in (lambda c:c.pop('tools'), lambda c:c.pop('media'),
                       lambda c:c['embeddings']['native_backend'].update(enabled=False),
                       lambda c:c['chat'].update(stream=False),
                       lambda c:c['template'].update(name_max_bytes=True),
                       lambda c:c['template'].update(roles=['user'])):
            new, evidence = self.extension(mutate)
            with self.subTest(mutate=mutate), self.assertRaisesRegex(
                    ValueError, 'application capabilities'):
                self.extended_permit(new, evidence, allow_capability_extension=True)

    def test_renderer_fingerprint_is_bound_separately_but_unknown_template_is_not_ignored(self):
        records = {name:copy.deepcopy(row['record']) for name,row in self.second.items()}
        for record in records.values():
            record['capabilities']['template']['renderer_source_sha256'] = 'e'*64
        evidence = bind_records(self.new, records)
        grant = self.extended_permit(self.new, evidence, automatic=True)
        self.assertEqual(grant['format'], migration.FORMAT)
        for profile in ('unknown-v5', 'qwen3.8-openai-v4'):
            invalid = copy.deepcopy(records)
            for record in invalid.values():
                record['capabilities']['template']['message_profile'] = profile
            evidence = bind_records(self.new, invalid)
            with self.assertRaises(ValueError):
                self.extended_permit(self.new, evidence, allow_capability_extension=True)

    def test_history_source_change_preserves_original_qualification_identity(self):
        records = {n:copy.deepcopy(r['record']) for n,r in self.first.items()}
        for record in records.values():
            record['capabilities']['template']['tool_history_source_sha256'] = '1'*64
        self.first = bind_records(self.old, records)
        updated = copy.deepcopy(records)
        for record in updated.values():
            record['capabilities']['template']['tool_history_source_sha256'] = '2'*64
        evidence = bind_records(self.new, updated)
        original = copy.deepcopy((self.first, evidence))
        grant = self.extended_permit(self.new, evidence, automatic=True)
        self.assertEqual(grant['format'], migration.FORMAT)
        self.assertEqual((self.first, evidence), original)
        self.assertNotEqual(migration.observations(self.old, self.first),
                            migration.observations(self.new, evidence))

    def test_template_fingerprints_reject_invalid_values_without_mutating_observation(self):
        for field in ('renderer_source_sha256', 'tool_history_source_sha256'):
            for value in (None, True, 1, '', 'g'*64, 'a'*63, ['a'*64]):
                caps = {'template':{field:value}}
                before = copy.deepcopy(caps)
                with self.subTest(field=field, value=value), self.assertRaisesRegex(
                        ValueError, 'template source identity'):
                    migration.semantic_capabilities(caps)
                self.assertEqual(caps, before)

    def test_history_fingerprint_cannot_hide_async_or_template_contract_loss(self):
        records = {n:copy.deepcopy(r['record']) for n,r in self.first.items()}
        for record in records.values():
            record['capabilities']['template']['tool_history_source_sha256'] = '1'*64
            record['capabilities'].setdefault('responses', {})['async_tools'] = {
                'profile':'q4t-async-tools-v1', 'late_results':True}
        self.first = bind_records(self.old, records)
        for change in (
                lambda c:c['responses']['async_tools'].update(late_results=False),
                lambda c:c['responses'].pop('async_tools'),
                lambda c:c['template'].update(message_profile='unknown-v9'),
                lambda c:c['template'].update(roles=['user'])):
            updated = copy.deepcopy(records)
            for record in updated.values():
                caps = record['capabilities']
                caps['template']['tool_history_source_sha256'] = '2'*64
                change(caps)
            evidence = bind_records(self.new, updated)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.extended_permit(self.new, evidence,
                                     allow_capability_extension=True)

    def test_combined_extension_and_capacity_preserves_historical_qualification(self):
        new, evidence = self.extension(capacity=True)
        with self.assertRaisesRegex(ValueError, 'explicit historical'):
            self.extended_permit(new, evidence, allow_capability_extension=True)
        grant = self.extended_permit(new, evidence, allow_capability_extension=True,
                                     allow_capacity_change=True)
        value = migration.candidate(self.pending, grant, self.stamp(9000))
        self.assertEqual(value['format'], policy.HISTORY_FORMAT)
        pending = self.pending['pending']
        self.assertEqual(value['history_bindings'][pending['request_id']]['registry_sha256'],
                         profile_contract.digest(self.old))
        self.assertEqual(value['pending'], pending)
        self.assertEqual(value['history'], self.pending['history'])
        migration.AuthorizedContract(grant).transition(self.pending, value)

    def test_actual_pending_and_history_survive_new_identity_without_time_credit(self):
        authorization = self.permit()
        for boot,second in [(self.boot,999999),(str(uuid.uuid4()),0)]:
            value = migration.candidate(self.pending,authorization,self.stamp(second,boot))
            self.assertEqual(value['registry_sha256'],profile_contract.digest(self.new))
            self.assertEqual(value['revision'],self.pending['revision']+1)
            for key in ('pending','history','selected','completed_generation','profiles',
                        'not_before_ns','light_since_ns'):
                self.assertEqual(value[key],self.pending[key])
            self.assertEqual(value['clock']['logical_ns'],self.pending['clock']['logical_ns'])
            self.assertEqual(policy.selected_for_launch(value),'light')
            migration.AuthorizedContract(authorization).transition(self.pending,value)

    def test_resigned_capability_loss_or_asset_change_is_not_a_compatible_version(self):
        for mutation in ('tools','embeddings','model_assets','model_files'):
            new = copy.deepcopy(self.new)
            records = {k:copy.deepcopy(v['record']) for k,v in self.second.items()}
            if mutation in ('tools','embeddings'):
                for record in records.values():record['capabilities'].pop(mutation)
            elif mutation == 'model_files':new['identity']['model_files']['config.json']='e'*64
            else:next(iter(new['identity']['model_assets'].values()))['ino'] += 1
            evidence = bind_records(new,records)
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):
                migration.permit(self.old,new,self.first,evidence,self.config,self.config)

    def test_explicit_policy_change_keeps_existing_hold_and_automatic_change_refused(self):
        for seconds in (60,600):
            config=dict(self.config,cooldown_seconds=seconds)
            with self.assertRaisesRegex(ValueError,'automatic fallback'):
                self.permit(config,automatic=True)
            value=migration.candidate(self.pending,self.permit(config),self.stamp(999999))
            self.assertEqual(value['not_before_ns'],max(self.pending['not_before_ns'],
                self.pending['history'][-1]['at_logical_ns']+seconds*ledger.SECOND))
            self.assertEqual(value['history'],self.pending['history'])
        self.permit(automatic=True)

    def test_runtime_contract_cannot_migrate_or_erase_budget_with_authorized_contract(self):
        authorization=self.permit()
        value=migration.candidate(self.pending,authorization,self.stamp(2))
        with self.assertRaises(ValueError):policy.transition(self.pending,value)
        for key,replacement in [('history',[]),('pending',None),('not_before_ns',0),
                                 ('registry_sha256','f'*64),('completed_generation',8)]:
            changed=dict(copy.deepcopy(value),**{key:replacement})
            with self.subTest(key=key),self.assertRaises((ValueError,KeyError,TypeError)):
                migration.AuthorizedContract(authorization).transition(self.pending,changed)

    def journal(self):
        path=self.fixture.directory/'state';path.mkdir(mode=0o700)
        binding=access_store.binding(path,str(uuid.uuid4()))
        profile_store.initialize_bound(binding,self.initial)
        profile_store.execute(binding,dict(sequence=1,op='commit',request_id=str(uuid.uuid4()),
            expected_revision=0,candidate=self.pending))
        class AuthorizedStore(profile_store.Store):
            contract=migration.AuthorizedContract(self.permit())
        value=migration.candidate(self.pending,self.permit(),self.stamp(10000))
        return path,binding,AuthorizedStore,value,str(uuid.uuid4())

    def test_unknown_migration_rename_requires_deployment_authority_to_resume(self):
        path,binding,writer_type,value,request=self.journal()
        with access_store.open_bound(binding,writer_type) as writer:
            with mock.patch.object(access_store.os,'replace',side_effect=OSError('before rename')):
                with self.assertRaises(OSError):writer.transact(request,1,value)
        self.assertTrue((path/'profile-selection/policy.pending').is_file())
        with self.assertRaises(ValueError):profile_store.execute(binding,dict(sequence=2,op='load'))
        with access_store.open_bound(binding,writer_type) as writer:
            self.assertTrue(writer.transact(request,1,value)['replayed'])
        self.assertEqual(profile_store.execute(binding,dict(sequence=3,op='load')),value)
        self.assertFalse((path/'profile-selection/policy.pending').exists())

    def test_real_postrename_receipt_loss_preserves_original_switch_and_one_migration(self):
        _,binding,writer_type,value,request=self.journal()
        with access_store.open_bound(binding,writer_type) as writer:
            original=os.fsync
            def fail(fd):
                if fd==writer.dir_fd:raise OSError('directory fsync receipt lost')
                return original(fd)
            with mock.patch.object(access_store.os,'fsync',side_effect=fail):
                with self.assertRaises(OSError):writer.transact(request,1,value)
        with access_store.open_bound(binding,writer_type) as writer:
            self.assertTrue(writer.transact(request,1,value)['replayed'])
            self.assertEqual(len(writer.head['state']['receipts']),2)
        actual=profile_store.execute(binding,dict(sequence=4,op='load'))
        self.assertEqual(actual,value)
        self.assertEqual(actual['history'],self.pending['history'])
        self.assertEqual(actual['clock']['logical_ns'],self.pending['clock']['logical_ns'])


    def program_extension(self):
        records, _ = self.discovery_extension()
        self.first = bind_records(self.old, copy.deepcopy(records))
        for record in records.values():
            response = record['capabilities']['responses']
            response['output_items'].extend(('program', 'program_output'))
            response['programmatic_tools'] = dict(profile='q4t-programmatic-tools-v1',
                enabled=True, allowed_callers=True, authenticated_continuation=True,
                isolated_worker=True, loaded_tools_only=True,
                caller_binding='program_call_id', schema_binding='invocation_time',
                automatic_tool_replay=False, model_restart_on_error=False)
        return records, bind_records(self.new, records)

    def test_program_extension_and_recovery_preserve_capabilities_and_budgets(self):
        records, evidence = self.program_extension()
        with self.assertRaisesRegex(ValueError, 'application capabilities'):
            self.extended_permit(self.new, evidence, automatic=True)
        grant = self.extended_permit(self.new, evidence, allow_capability_extension=True)
        self.assertEqual(grant['format'], migration.EXTENSION_FORMAT)
        with self.assertRaisesRegex(ValueError, 'application capabilities'):
            migration.permit(self.new, self.old, evidence, self.first,
                self.config, self.config, allow_capability_extension=True)
        same = bind_records(self.old, copy.deepcopy(records))
        for record in records.values():
            record['capabilities']['responses']['output_items'].reverse()
        reordered = bind_records(self.new, records)
        grant = migration.permit(self.old, self.new, same, reordered,
            self.config, self.config, automatic=True)
        initial = policy.initial(self.old, self.stamp(0), self.config)
        pending = policy.prepare(initial, 'light', 'sustained_memory_pressure',
                                 str(uuid.uuid4()), 7, self.stamp(1))
        moved = migration.candidate(pending, grant, self.stamp(999999))
        for key in ('history', 'pending', 'not_before_ns', 'selected', 'profiles',
                    'completed_generation', 'light_since_ns'):
            self.assertEqual(moved[key], pending[key])
        self.assertEqual(moved['clock']['logical_ns'], pending['clock']['logical_ns'])

    def test_program_outputs_require_paired_types_and_authenticated_implementation(self):
        records, _ = self.program_extension()
        original = records['primary']['capabilities']
        self.assertTrue(migration.semantic_capabilities(original)['responses']['output_items']['program'])
        mutations = [lambda r:r['output_items'].remove('program'),
                     lambda r:r['output_items'].remove('program_output'),
                     lambda r:r.pop('output_items'),
                     lambda r:r.update(output_items=['message']),
                     lambda r:r['output_items'].append('program'),
                     lambda r:r.pop('programmatic_tools')]
        for key, value in [('enabled', False), ('allowed_callers', 1),
                           ('authenticated_continuation', False),
                           ('isolated_worker', False), ('loaded_tools_only', False),
                           ('profile', 'unknown'), ('caller_binding', 'latest'),
                           ('schema_binding', 'latest'), ('automatic_tool_replay', True),
                           ('model_restart_on_error', True)]:
            mutations.append(lambda r,k=key,v=value:r['programmatic_tools'].update({k:v}))
        for mutate in mutations:
            changed = copy.deepcopy(original)
            mutate(changed['responses'])
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                migration.semantic_capabilities(changed)

    def test_program_file_upgrade_keeps_v1_and_requires_complete_v2_contract(self):
        records, _ = self.program_extension()
        for row in records.values():
            row['capabilities']['responses']['programmatic_tools'].update(
                output_media='q4t_program_content_v1', direct_network_or_filesystem=False,
                shared_media_budget=True, shared_output_budget=True, shared_native_call_budget=True)
        self.first = bind_records(self.old, copy.deepcopy(records))
        extension = dict(inline_file_output='data_url', max_vm_output_bytes=1048576,
                         program_state_versions=[1, 2], new_program_state_version=2)
        for row in records.values():
            row['capabilities']['responses']['programmatic_tools'].update(extension)
        second = bind_records(self.new, records)
        upgrade = self.extended_permit(self.new, second, allow_capability_extension=True)
        self.assertEqual(upgrade['format'], migration.EXTENSION_FORMAT)
        for auto in (False, True):
            with self.assertRaisesRegex(ValueError, 'application capabilities'):
                migration.permit(self.new, self.old, second, self.first, self.config, self.config,
                                 allow_capability_extension=True, automatic=auto)
        with self.assertRaisesRegex(ValueError, 'application capabilities'):
            self.extended_permit(self.new, second, automatic=True)
        self.first = bind_records(self.old, copy.deepcopy(records))
        self.assertTrue(self.extended_permit(self.new, second, automatic=True)['automatic'])

        contract = records['primary']['capabilities']
        changes = [('program_state_versions', versions) for versions in (
            [2], [1], [2, 1], [1, 1, 2], [1, 2, 3], [True, 2], [1, 2.0])]
        changes.extend([('new_program_state_version', 1), ('new_program_state_version', 2.0),
                        ('inline_file_output', 'url'), ('max_vm_output_bytes', 1048577),
                        ('max_vm_output_bytes', 1048576.0), ('shared_media_budget', 1),
                        ('shared_native_call_budget', False), ('shared_output_budget', False),
                        ('direct_network_or_filesystem', 0), ('output_media', 'other')])
        missing = [(key, None) for key in extension]
        for key, value in missing + changes:
            changed = copy.deepcopy(contract)
            tool = changed['responses']['programmatic_tools']
            if value is None:
                del tool[key]
            else:
                tool[key] = value
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, 'program file'):
                migration.semantic_capabilities(changed)

    def test_recovery_rejects_json_type_changes_even_inside_capability_arrays(self):
        records, _ = self.program_extension()
        for row in records.values():
            row['capabilities']['responses']['programmatic_tools']['modes'] = [{'version': 1}]
        self.first = bind_records(self.old, copy.deepcopy(records))
        for value in (True, 1.0):
            for row in records.values():
                row['capabilities']['responses']['programmatic_tools']['modes'] = [{'version': value}]
            second = bind_records(self.new, records)
            for auto in (False, True):
                with self.subTest(value=value, auto=auto), self.assertRaisesRegex(
                        ValueError, 'application capabilities'):
                    self.extended_permit(self.new, second,
                                         allow_capability_extension=True, automatic=auto)


if __name__=='__main__':unittest.main()
