"""Check the independent eight-file reader, including the registered tool cursor."""
import io
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci import client_handoff as clients


def verify():
    proof = json.loads((HERE/'readback.json').read_bytes())
    old = json.loads((HERE.parent/'serve-agent-tool-names-reader-20261223'/'readback.json').read_bytes())
    assert proof['previous_archive_sha256'] == old['final_archive_sha256']
    assert proof['final_archive_sha256'] == '8bf34b3bb44e0a992b4ceda704b7a6b7125f2ab85ae5a4b6efbe5075895f9f06'
    digest = proof['final_archive_sha256']
    guide = (HERE / 'README.md').read_text()
    assert f'build/clients/{digest}/{clients.PACKAGE}' in guide and f'`{digest}`' in guide
    assert set(proof['files']) == set(old['files']) == set(clients.FILES)
    changes = [k for k in clients.FILES if proof['files'][k] != old['files'][k]]
    assert changes == proof['changed'] == [p for p in clients.FILES if p.endswith(('/stream_client.py','/stream_client.mjs'))]
    print('eight files, two updated Responses reader files')
    return proof


def replay(path):
    proof = verify()
    data = path.read_bytes()
    clients.verify_archive(io.BytesIO(data), proof['final_archive_sha256'], proof['files'])
    with tempfile.TemporaryDirectory(dir=path.resolve().parent) as tmp:
        root = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            for name, digest in proof['files'].items():
                part = root/name
                part.parent.mkdir(parents=True, exist_ok=True)
                part.write_bytes(archive.extractfile(name).read())
                assert sha256(part.read_bytes()).hexdigest() == digest
        for name in ('tools/serve_responses/test_stream_client.py',
                     'tools/serve_responses/test_stream_client.mjs',
                     'docs/evidence/serve-prompts-business-20261110/background-replay.wire',
                     *(f'docs/evidence/serve-{family}/{name}{ext}' for family,names in (
                         ('access-program-business-20261110',('explicit','standard','implicit','fallback')),
                         ('prompt-cache-business-20261110',('hit','target')),
                         ('compaction-business-20261109',('automatic',)))
                       for name in names for ext in ('.wire','.request.json')),
                     *(f'docs/evidence/serve-moderation-business-20261110/{k}{ext}'
                       for k in ('score','score-failure','tool','prewarm','input_block','output_block')
                       for ext in ('.wire','.request.json'))):
            (root/name).parent.mkdir(parents=True, exist_ok=True)
            (root/name).write_bytes((ROOT/name).read_bytes())
        module = 'tools.serve_responses.test_stream_client.PromptBindingTests.test_'
        tests = ['registered_program_projects_children_only_as_history',
                 'registered_agent_and_program_batch_order',
                 'registered_program_projected_child_result',
                 'registered_agent_shared_ids_and_inherited_waits',
                 'registered_agent_local_shell_result_alias',
                 'retained_message_history',
                 'retained_message_tool_and_resume',
                 'submitted_message_sources',
                 'submitted_message_selector',
                 'submitted_message_tool_and_resume',
                 'registered_generation_template_binding',
                 'registered_generation_override_checks_original_limits',
                 'registered_generation_definition_bytes',
                 'registered_schema_result_binding',
                 'registered_schema_dialects',
                 'registered_schema_discovery',
                 'registered_client_names',
                 'registered_client_live_selection',
                 'registered_client_activation',
                 'registered_action_shell_limits',
                 'registered_action_slots',
                 'registered_action_private_shell',
                 'registered_action_container_lifetime',
                 'registered_action_complete_history',
                 'registered_interpreter_container_lifetime',
                 'registered_interpreter_declarations',
                 'registered_interpreter_lookup',
                 'registered_interpreter_complete_history',
                 'registered_interpreter_public_snapshot',
                 'registered_web_search_live_overrides_before_lookup',
                 'registered_web_search_mixed_number_bytes',
                 'registered_web_search_complete_history',
                 'registered_web_search_selection_boundaries',
                 'registered_file_search_effective_catalog',
                 'registered_file_search_complete_history',
                 'registered_file_search_declaration_boundaries',
                 'registered_mcp_reference_byte_limits',
                 'registered_mcp_activation_limits',
                 'registered_mcp_declaration_boundaries',
                 'registered_mcp_original_selector_and_definition_budget',
                 'registered_mcp_fresh_directory_on_an_inherited_turn',
                 'registered_search_catalog_boundaries',
                 'registered_search_inherited_batch',
                 'registered_search_split_targets',
                 'registered_search_inherited_activation_order',
                 'registered_agent_split_targets',
                 'split_agent_history_pins_the_original_boundary',
                 'registered_agent_literal_requires_named_view_before_io',
                 'registered_agent_reference_requires_selector_before_io',
                 'registered_mcp_checks_fragments_and_partial_errors',
                 'registered_mcp_requires_current_approval_across_history',
                 'registered_mcp_binds_cursor_and_call_ids_before_io',
                 'registered_actions_use_original_local_result_and_submitted_shell_shape',
                 'registered_actions_only_publish_current_calls',
                 'registered_actions_pin_changes_before_cancel_or_resume',
                 'registered_history_reasoning_cannot_split_parallel_results',
                 'registered_history_leading_compaction_needs_original',
                 'registered_history_keeps_call_constraints',
                 'registered_history_before_lookup_and_cancel',
                 'registered_selection_partial_progress',
                 'registered_selection_retained_responses',
                 'registered_selection_resume_and_cancel',
                 'registered_moderation_prewarm_with_reasoning',
                 'registered_moderation_retained_receipts',
                 'registered_moderation_binds_before_resume_and_cancel',
                 'registered_generation_overridden_instruction_budget',
                 'registered_generation_explicit_invalid_before_cancel',
                 'registered_generation_binds_cursor_before_lookup',
                 'registered_generation_cancel_freezes_template',
                 'registered_text_replaces_inactive_schema',
                 'registered_text_format_binds_before_the_first_echo',
                 'registered_text_invalid_before_io',
                 'registered_original_result_precedes_direct_submission',
                 'registered_original_result_is_bound_before_io_and_resume',
                 'registered_reference_pins_lossless_page_numbers',
                 'registered_references_require_independent_originals',
                 'registered_reference_cursor_pins_literal_and_identity',
                 'registered_reference_preflight_precedes_lookup_and_cancel',
                 'registered_search_and_client_calls_share_identifiers',
                 'registered_results_reserve_both_identifiers',
                 'registered_result_target_is_pinned_before_resume',
                 'only_paired_completed_template_searches_supply_a_client_tool',
                 'registered_search_query_is_pinned_before_resume',
                 'registered_catalog_pins_new_calls_before_resume',
                 'prompt_echo_cannot_relax_local_tool_controls',
                 'prompt_version_inherits_score_count_and_binds_tool_delivery',
                 'prompt_probability_checkpoint_keeps_profile_private_and_bound']
        subprocess.run([sys.executable, '-IB', '-c',
                        'import sys,unittest;sys.path.insert(0,".");unittest.main(module=None)',
                        'tools.serve_responses.test_stream_client.ReceiptLookupTests.test_agent_configuration_checks_the_operation_before_access',
                        'tools.serve_responses.test_stream_client.ReceiptLookupTests.test_hosted_agent_names_check_the_effective_directory',
                        'tools.serve_responses.test_stream_client.DiscoveryTests.test_hosted_agent_names_check_completed_search',
                        'tools.serve_responses.test_stream_client.DiscoveryTests.test_hosted_agent_names_after_search_budget',
                        'tools.serve_responses.test_stream_client.ReceiptLookupTests.test_original_tool_choice_blocks_all_io',
                        'tools.serve_responses.test_stream_client.ReceiptLookupTests.test_original_tool_choice_at_mcp_bounds_and_missing_history',
                        'tools.serve_responses.test_stream_client.DelegatedResultTests.test_original_tool_choice_required_accepts_agent_receipts',
                        *(module+case for case in tests)], cwd=root, timeout=60, check=True)
        pattern = '^(original tool choice |hosted agent names |agent configuration |retained message |submitted message |registered schema |registered client |registered action |registered interpreter |registered web search |registered file search |registered search catalog |registered search split |registered search inherited |split agent history |registered program |registered agent |registered MCP |registered actions |registered history |registered selection |registered moderation |registered generation |registered text |registered original result|registered reference|registered search and client calls|registered results reserve|changed registered result target|only paired completed template searches|changed registered search query|prompt echo cannot relax|changed registered declarations|registered prompt scores bind|signed prompt cursor binds)'
        results = subprocess.check_output(['node','--test','--test-reporter=tap','--test-name-pattern='+pattern,
                                           'tools/serve_responses/test_stream_client.mjs'],
                                          cwd=root, timeout=60, text=True)
        assert '# pass 93' in results.splitlines()
        print('94 Python and 93 Node checks passed in the isolated reader')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    if len(sys.argv) == 1:
        verify()
    elif len(sys.argv) == 2:
        replay(Path(sys.argv[1]))
    else:
        raise SystemExit('Optionally pass an archive under the project lease')
