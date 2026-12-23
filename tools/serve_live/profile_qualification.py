"""Bind retained Live business to the capacities and binaries a package can use."""
import json
from pathlib import Path

from tools.serve_ops import contracts
from tools.serve_recovery import profile_acceptance, profile_contract
from tools.serve_service import package


def observations(directory, accepted):
    """Recheck both actual HTTP observations and the accepted deployment actors."""
    directory = Path(directory).resolve(strict=True)
    environment = profile_acceptance.environment(package.read(directory/'lease/exit.json'),
        [json.loads(line) for line in (directory/'lease/nvml-queries.jsonl').read_text().splitlines()],
        [package.read(directory/name/'cleanup.json') for name in profile_contract.NAMES])
    package.require(package.same_json(accepted['environment'], environment) and
                    len(accepted['results']) == len(profile_contract.NAMES) and
                    set(accepted['profiles']) == set(profile_contract.NAMES),
                    'Live qualification differs from the monitored two-profile business run')
    profiles = {}
    capabilities = []
    for i, name in enumerate(profile_contract.NAMES):
        phase = directory/name
        plan = package.read(phase/'plan.json')
        result = package.read(phase/'result.json')
        observed = package.read(phase/'observation.json')
        config = package.read(phase/'configuration.wire')
        declared = package.read(phase/'capabilities.json')
        caps = plan['capacity']
        protocol = config['protocol_source_sha256']
        binary = accepted['engine_sha256']
        workers = package.accepted_live_workers(plan, binary)
        package.require(plan['name'] == observed['profile'] == name and
                        package.same_json(result, accepted['results'][i]) and
                        result['status'] == 'PASS' and result['default_unchanged'] and
                        all(result['counts'][k] == 1 for k in
                            ('starts', 'ingress_starts', 'sdk_posts', 'chats')) and
                        result['binary_sha256'] == plan['binary_sha256'] == binary and
                        package.sha(phase/'engine/q4t') == binary and
                        Path(plan['binary']).resolve() == (phase/'engine/q4t').resolve() and
                        package.sha(plan['ingress']) == plan['ingress_sha256'] ==
                        accepted['ingress_sha256'], 'Live profile run or binary identity differs')
        package.require(package.same_json(observed, accepted['profiles'][name]) and
                        package.same_json(caps, observed['capacity']) and
                        declared['protocol_source_sha256'] == observed['protocol'] == protocol and
                        observed['worker_files'] == workers['files'] and
                        config['live_worker_profile'] == workers['profile'] and
                        observed['mtp_enabled'] is caps['mtp_enabled'] and
                        observed['recordings_enabled'] is True and
                        config['application_state']['live_recordings'] is True,
                        'Live profile observation differs')
        for filename, digest in workers['files'].items():
            package.read_live_worker(phase/'engine'/filename, digest)
        chat = package.read(phase/'core-after.wire')['choices'][0]
        package.require(chat['message']['content'].strip() == observed['returned_chat'] == '42'
                        and chat['finish_reason'] == 'stop' and observed['media_created'] == 201
                        and observed['session_closed'] is True and observed['conversation'] ==
                        ('created' if name == 'primary' else 'recovered'),
                        'Live SDK, stored conversation or Chat result differs')
        classified = contracts.configuration(config, version=5)
        profile_contract.configuration(caps, classified)
        memory = config['startup_memory']['checks']['before_allocations']
        profile_contract.startup_memory(memory)
        capabilities.append(declared)
        profiles[name] = dict(capacity=caps, configuration=classified, startup_memory=memory,
            workers=workers, protocol_sha256=protocol,
            evidence_sha256={p: package.sha(phase/p) for p in (
                'configuration.wire', 'capabilities.json', 'core-after.wire',
                'observation.json', 'result.json', 'cleanup.json', 'plan.json')})
        if 'outbound_sip_handoff' in plan:
            from tools.serve_live import outbound_profiles
            current = profiles[name]['evidence_sha256']
            current.update(outbound_profiles.verify(phase, plan, declared, current))
            continue
        if 'realtime_transcription_handoff' in plan:
            from tools.serve_responses import realtime_credential_profiles as credential_profiles
            current = profiles[name]['evidence_sha256']
            current.update(credential_profiles.verify(phase, plan, declared, current))
            continue
        if 'vector_batch_handoff' in plan:
            from tools.serve_responses import vector_batch_profiles as vector_batches
            current = profiles[name]['evidence_sha256']
            current.update(vector_batches.verify(phase, plan, declared, current))
            continue
        if 'hosted_skill_handoff' in plan:
            from tools.serve_responses import hosted_skill_profiles as hosted_skills
            current = profiles[name]['evidence_sha256']
            current.update(hosted_skills.verify(phase, plan, declared, current))
            continue
        if 'vector_file_handoff' in plan:
            from tools.serve_responses import vector_file_profiles as vector_files
            current = profiles[name]['evidence_sha256']
            current.update(vector_files.verify(phase, plan, declared, current))
            continue
        if 'vault_name_handoff' in plan:
            from tools.serve_responses import vault_name_profiles as vaults
            current = profiles[name]['evidence_sha256']
            current.update(vaults.verify(phase, plan, declared, current))
            continue
        if 'vault_metadata_handoff' in plan:
            from tools.serve_responses import vault_metadata_profiles as vaults
            current = profiles[name]['evidence_sha256']
            current.update(vaults.verify(phase, plan, declared, current))
            continue
        if 'metadata_filter_handoff' in plan:
            from tools.serve_responses import metadata_filter_profiles as filters
            current = profiles[name]['evidence_sha256']
            current.update(filters.verify(phase, plan, declared, current))
            continue
        if 'chatkit_managed_ticket_handoff' in plan:
            from tools.serve_responses import chatkit_ticket_profiles as tickets
            current = profiles[name]['evidence_sha256']
            current.update(tickets.verify(phase, plan, declared, current))
            continue
        if 'video_graphics_handoff' in plan:
            from tools.serve_responses import video_graphics_profiles as graphics
            current = profiles[name]['evidence_sha256']
            current.update(graphics.verify(phase, plan, declared, current))
            continue
        if 'vector_store_expiration' in plan:
            from tools.serve_audit import vector_expiration_profiles as expiry
            current = profiles[name]['evidence_sha256']
            current.update(expiry.verify(phase, plan, declared, current))
            continue
        if 'environment_file_pages' in plan:
            from tools.serve_responses import environment_file_page_profiles as pages
            current = profiles[name]['evidence_sha256']
            current.update(pages.verify(phase, plan, declared, current))
            continue
        if 'voice_deletion' in plan:
            from tools.native_tts import voice_deletion_profiles
            current = profiles[name]['evidence_sha256']
            current.update(voice_deletion_profiles.verify(phase, plan, declared, current))
            continue
        if 'vector_ingestion_outcomes' in plan:
            from tools.serve_audit import vector_ingestion_profiles
            current = profiles[name]['evidence_sha256']
            current.update(vector_ingestion_profiles.verify(phase, plan, declared, current))
            continue
        if 'vector_store_views' in plan:
            from tools.serve_audit import vector_store_view_profiles as views
            current = profiles[name]['evidence_sha256']
            current.update(views.verify(phase, plan, declared, current))
            continue
        if 'completion_candidate_limit' in plan:
            from tools.serve_completions import boundary_profiles

            current = profiles[name]['evidence_sha256']
            current.update(boundary_profiles.verify(phase, plan, declared, current))
            continue
        if 'responses_include_projection' in plan:
            from tools.serve_responses import include_projection_profiles
            current = profiles[name]['evidence_sha256']
            current.update(include_projection_profiles.verify(phase, plan, declared, current))
            continue
        if 'responses_producer_handoff' in plan:
            from tools.serve_responses import producer_profiles
            current = profiles[name]['evidence_sha256']
            current.update(producer_profiles.verify(phase, plan, declared, current))
            continue
        if 'overlap_transcription_handoff' in plan:
            from tools.native_asr import overlap_profiles
            current = profiles[name]['evidence_sha256']
            current.update(overlap_profiles.verify(phase, plan, declared, current))
            continue
        if 'responses_stream_text_handoff' in plan:
            from tools.serve_audit import stream_text_profiles
            current = profiles[name]['evidence_sha256']
            current.update(stream_text_profiles.verify(phase, plan, declared, current))
            continue
        if 'web_provider_handoff' in plan:
            from tools.serve_responses import web_provider_profiles
            current = profiles[name]['evidence_sha256']
            current.update(web_provider_profiles.verify(phase, plan, declared, current))
            continue
        if 'batch_cancellation_handoff' in plan:
            from tools.serve_audit import batch_cancel_profiles
            current = profiles[name]['evidence_sha256']
            current.update(batch_cancel_profiles.verify(phase, plan, declared, current))
            continue
        if 'standalone_diagnostic_output' in plan:
            from tools.serve_audit import diagnostic_profiles
            current = profiles[name]['evidence_sha256']
            current.update(diagnostic_profiles.verify(phase, plan, declared, current))
            continue
        if 'concurrent_upload_completion' in plan:
            from tools.serve_responses import upload_completion_profiles
            current = profiles[name]['evidence_sha256']
            current.update(upload_completion_profiles.verify(phase, plan, declared, current))
            continue
        if 'chatkit_pending_browser_handoff' in plan:
            from tools.serve_responses import chatkit_pending_profiles
            current = profiles[name]['evidence_sha256']
            current.update(chatkit_pending_profiles.verify(phase, plan, declared, current))
            continue
        if 'asset_reader_retrieval' in plan:
            from tools.native_embedding import asset_retrieval_profiles
            current = profiles[name]['evidence_sha256']
            current.update(asset_retrieval_profiles.verify(phase, plan, declared, current))
            continue
        if 'cursor_page_handoff' in plan:
            from tools.serve_responses import cursor_profiles
            current = profiles[name]['evidence_sha256']
            current.update(cursor_profiles.verify(phase, plan, declared, current))
            continue
        if 'agent_turn_cache_handoff' in plan:
            from tools.serve_responses import agent_turn_cache_profiles
            current = profiles[name]['evidence_sha256']
            current.update(agent_turn_cache_profiles.verify(phase, plan, declared, current))
            continue
        if 'recording_download_handoff' in plan:
            from tools.serve_live import recording_profiles
            current = profiles[name]['evidence_sha256']
            current.update(recording_profiles.verify(phase, plan, declared, current))
            continue
        if {'chatkit_actions_handoff', 'chatkit_browser_output_handoff',
            'chatkit_generation_handoff', 'chatkit_workflow_handoff',
            'chatkit_image_handoff', 'chatkit_widget_handoff', 'agent_session_control_handoff',
            'response_media_handoff', 'visual_answer_handoff', 'visual_frame_handoff', 'eval_cancel_handoff',
            'response_failure_handoff', 'video_clip_handoff', 'quickdraw_region_handoff', 'tool_map_handoff',
            'null_assistant_history_handoff', 'stored_parts_handoff', 'conversation_compaction_handoff',
            'approval_identifiers_handoff', 'local_shell_handoff', 'client_patch_handoff', 'client_shell_handoff', 'program_fork_handoff',
            'video_track_grid_handoff', 'chatkit_interrupted_retry_handoff', 'video_layer_handoff', 'cache_retention_handoff',
            'mcp_error_sdk_handoff', 'compact_window_handoff', 'compact_media_handoff',
            'program_sdk_reader_handoff', 'node_sdk_reader_handoff'}.intersection(plan):
            from tools.serve_responses import chatkit_actions_profiles
            profiles[name]['evidence_sha256'].update(chatkit_actions_profiles.verify(phase, plan, declared))
            continue
        if 'chatkit_retry_handoff' in plan:
            from tools.serve_responses import chatkit_retry_profiles
            profiles[name]['evidence_sha256'].update(chatkit_retry_profiles.verify(phase, plan, declared))
            continue
        if 'stored_refusal_handoff' in plan:
            from tools.serve_chat_storage import refusal_profiles
            profiles[name]['evidence_sha256'].update(refusal_profiles.verify(phase, plan, declared))
            continue
        if 'typed_history_handoff' in plan:
            from tools.serve_protocol import typed_history_profiles
            profiles[name]['evidence_sha256'].update(typed_history_profiles.verify(phase, plan, declared))
            continue
        if 'alternate_track_handoff' in plan:
            from tools.serve_responses import video_track_profiles
            profiles[name]['evidence_sha256'].update(video_track_profiles.verify(phase, plan, declared))
            continue
        if 'video_characters' in declared or 'video_character_handoff' in plan:
            from tools.serve_responses import video_character_profiles
            profiles[name]['evidence_sha256'].update(video_character_profiles.verify(phase, plan, declared))
            continue
        if 'input_transcribe' in declared.get('chatkit', {}) or 'chatkit_dictation_handoff' in plan:
            from tools.serve_responses import chatkit_dictation_profiles
            profiles[name]['evidence_sha256'].update(chatkit_dictation_profiles.verify(phase, plan, declared))
            continue
        if 'assistant_pagination_handoff' in plan:
            from tools.serve_responses import assistant_pagination_profiles
            profiles[name]['evidence_sha256'].update(assistant_pagination_profiles.verify(phase, plan, declared))
            continue
        if ('two_phase_document_upload' in declared.get('chatkit', {}) or 'chatkit_upload_handoff' in plan):
            from tools.serve_responses import chatkit_upload_profiles
            profiles[name]['evidence_sha256'].update(chatkit_upload_profiles.verify(phase, plan, declared))
            continue
        if ('item_feedback' in declared.get('chatkit', {}) or 'chatkit_feedback_handoff' in plan):
            from tools.serve_responses import chatkit_feedback_profiles
            proofs = chatkit_feedback_profiles.verify(phase, plan, declared)
            profiles[name]['evidence_sha256'].update(proofs)
            continue
        if ('meteor' in declared.get('evals', {}).get('text_similarity', [])
                or 'eval_meteor_handoff' in plan):
            from tools.serve_responses import eval_meteor_profiles
            proofs = eval_meteor_profiles.verify(phase, plan, declared)
            profiles[name]['evidence_sha256'].update(proofs)
            continue
        if ('non_mapping_text' in declared.get('tools', {}).get('history', {})
                or 'history_arguments_handoff' in plan):
            from tools.serve_protocol import history_argument_profiles
            profiles[name]['evidence_sha256'].update(history_argument_profiles.verify(phase, plan, declared))
            continue
        if 'project_safety' in declared or 'project_safety_handoff' in plan:
            from tools.serve_responses import safety_profiles
            profiles[name]['evidence_sha256'].update(safety_profiles.verify(phase, plan, declared))
            continue
        if 'evals' in declared or 'eval_handoff' in plan:
            from tools.serve_responses import eval_profiles
            profiles[name]['evidence_sha256'].update(eval_profiles.verify(phase, plan, declared))
            continue
        if 'chatkit' in declared or 'chatkit_handoff' in plan:
            from tools.serve_responses import chatkit_profiles
            profiles[name]['evidence_sha256'].update(chatkit_profiles.verify(phase, plan, declared))
            continue
        if ('hosted_environment_lifecycle' in declared or 'environment_handoff' in plan or
                'preparation_handoff' in plan):
            from tools.serve_responses import environment_lifecycle_profiles
            profiles[name]['evidence_sha256'].update(environment_lifecycle_profiles.verify(phase, plan, declared))
            continue
        if 'webhooks' in declared or 'webhook_handoff' in plan:
            from tools.serve_responses import webhook_profiles
            profiles[name]['evidence_sha256'].update(webhook_profiles.verify(phase, plan, declared))
            continue
        if 'agent_automations' in declared or 'automation_handoff' in plan:
            from tools.serve_responses import automation_profiles
            profiles[name]['evidence_sha256'].update(automation_profiles.verify(phase, plan, declared))
            continue
        if 'translations' in declared['realtime'] or 'translation_transport' in plan:
            from tools.serve_realtime import translation_profiles
            profiles[name]['evidence_sha256'].update(translation_profiles.verify(phase, plan, declared))
            continue
        if 'hosted_python' in declared or 'code_handoff' in plan:
            from tools.serve_responses import code_profiles
            profiles[name]['evidence_sha256'].update(code_profiles.verify(phase, plan, declared))
            continue
        if 'container_workspaces' in declared or 'skill_handoff' in plan:
            from tools.serve_responses import skill_profiles
            profiles[name]['evidence_sha256'].update(skill_profiles.verify(phase, plan, declared))
            continue
        if 'assistants' in declared or 'assistant_handoff' in plan:
            from tools.serve_responses import assistant_profiles
            profiles[name]['evidence_sha256'].update(assistant_profiles.verify(phase, plan, declared))
            continue
        if 'translations' in declared or 'media_client_change' in plan:
            from tools.native_asr import translation_profiles
            profiles[name]['evidence_sha256'].update(translation_profiles.verify(phase, plan, declared))
            continue
        if 'beta_query_selector' in declared.get('responses', {}) or 'beta_change' in plan:
            from tools.serve_responses import beta_profile_acceptance
            proofs = beta_profile_acceptance.verify(phase, plan, declared)
            profiles[name]['evidence_sha256'].update(proofs)
        if 'multi_agent' in declared.get('responses', {}) or 'agent_change' in plan:
            from tools.serve_responses import agent_profile_acceptance
            profiles[name]['evidence_sha256'].update(
                agent_profile_acceptance.verify(phase, plan, declared))
        if 'agent_interruption' in plan:
            from tools.serve_responses import interruption_profile_acceptance
            profiles[name]['evidence_sha256'].update(
                interruption_profile_acceptance.verify(phase, plan))
        if 'agent_registration' in declared or 'agent_registration' in plan:
            from tools.serve_responses import registration_profile_acceptance
            profiles[name]['evidence_sha256'].update(
                registration_profile_acceptance.verify(phase, plan, declared))
        if 'agent_sessions' in declared or 'agent_sessions' in plan:
            from tools.serve_responses import session_profile_acceptance
            profiles[name]['evidence_sha256'].update(
                session_profile_acceptance.verify(phase, plan, declared))
        if 'agent_vaults' in declared or 'agent_vaults' in plan:
            from tools.serve_responses import vault_profile_acceptance
            profiles[name]['evidence_sha256'].update(
                vault_profile_acceptance.verify(phase, plan, declared))
    profile_contract.capability_pair(*capabilities)
    package.require(profiles['primary']['workers'] == profiles['light']['workers'] and
                    profiles['primary']['protocol_sha256'] == profiles['light']['protocol_sha256'],
                    'Live profiles would install different runtime identities')
    return dict(format='q4t-live-profile-observations-v1', engine_sha256=accepted['engine_sha256'],
                ingress_sha256=accepted['ingress_sha256'], profiles=profiles)
