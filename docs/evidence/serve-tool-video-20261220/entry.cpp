#include "q4t/test.h"
#include "q4t/server/object_store.h"
#include "q4t/io/base64.h"
#include "q4t/server/file_document_worker.h"
#include "q4t/server/file_pdf.h"
#include "q4t/server/file_video.h"
#include "q4t/server/file_webp.h"
#include "q4t/server/files.h"
#include "q4t/server/tool_result_schema.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  if (int code = MaybeRunFileDocumentWorker(argc, argv); code >= 0)
    return code;
  if (int code = MaybeRunFileWebpWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunFileVideoWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunFilePdfWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunToolResultWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunObjectWorker(argc, argv); code >= 0) return code;
  return q4t::test::RunTests({
      "responses_resolved_history_checks_offsets_before_rendering",
      "responses_optional_function_output_id_uses_pending_owner",
      "responses_optional_function_output_requires_same_program_parent",
      "responses_consecutive_synchronous_tool_rounds_keep_call_boundaries",
      "responses_multi_agent_history_validates_and_renders_typed_pairs",
      "responses_input_malformed_tool_type_is_not_unresolved_capability",
      "responses_input_web_history_preserves_observed_status_and_action",
      "responses_input_interpreter_status_and_unknown_code_round_trip",
      "responses_input_hosted_history_keeps_later_client_call_independent",
      "responses_input_tool_status_is_specific_to_its_item_type",
      "responses_input_instructions_roles_and_original_metadata",
      "responses_budget_errors_use_public_field_names",
      "responses_input_plain_text_empty_parts_and_refusal_order",
      "responses_input_reasoning_parallel_calls_and_reverse_results",
      "responses_input_custom_history_keeps_unstructured_bytes",
      "responses_input_rejected_arguments_need_their_actual_tool_result",
      "responses_input_missing_result_points_to_unanswered_invocation",
      "responses_input_invalid_tools_never_fabricate_results",
      "responses_input_image_detail_and_tool_media_not_dropped",
      "responses_input_unresolved_state_explicit_and_malformed_distinct",
      "responses_input_tools_resolve_strict_defaults_and_effective_schema",
      "responses_input_tools_strict_opt_out_fallback_and_explicit_failure",
      "responses_input_tools_allowed_custom_and_source_errors",
      "responses_namespace_definitions_preserve_public_identity_and_defaults",
      "responses_namespace_selection_is_explicit_and_never_arbitrary",
      "responses_namespace_paths_duplicates_and_callable_budget",
      "responses_namespace_history_maps_without_current_declarations",
      "responses_completed_assistant_text_keeps_pending_parallel_batch",
      "responses_steered_user_input_preserves_saved_call_and_canonical_order",
      "responses_namespace_native_search_preserves_original_binding_index",
      "responses_custom_grammar_flat_format_preserves_public_definition",
      "hosted_python_tool_choice_is_mapped_to_an_owned_builtin",
      "responses_local_shell_history_binds_real_argv_and_result",
      "responses_local_shell_selectors_require_the_declared_builtin",
      "responses_patch_history_preserves_the_operation_and_failure",
      "responses_program_patch_results_require_original_family_and_parent",
      "responses_shell_history_preserves_actions_and_each_command_outcome",
      "responses_local_shell_environment_selection_and_skill_metadata",
      "responses_async_definitions_bind_function_custom_and_direct_caller",
      "responses_async_late_results_preserve_chronology_and_chat_boundary",
      "responses_async_optional_id_waits_for_unambiguous_result",
      "responses_async_mixed_batch_keeps_synchronous_result_requirement",
      "responses_missing_parallel_result_locates_previous_or_reference",
      "responses_async_rejects_late_orphan_duplicate_type_and_caller",
      "responses_async_done_precedes_independent_text_and_only_once",
      "responses_async_partial_and_mixed_calls_do_not_continue",
      "responses_async_history_definitions_survive_none_without_dispatch",
      "responses_async_execution_restart_queue_late_result_and_isolation",
      "responses_async_opaque_ids_preserve_binding_without_prompt_noise",
      "responses_async_schema_binding_rejects_execution_policy_rewrite",
      "responses_async_truncation_and_compaction_keep_unreturned_call",
      "responses_async_rate_reserves_one_extra_step_and_cancel_keeps_call",
      "responses_async_reasoning_steps_preserve_pending_history_policy",
      "responses_async_media_results_keep_original_feature_order_and_ids",
      "responses_context_parallel_calls_and_outputs_are_not_split",
      "responses_context_reasoning_remains_attached_to_following_item",
      "responses_context_does_not_hide_invalid_tool_history_or_quota",
      "responses_context_preserves_source_parts_through_phase_and_guidance",
      "responses_discovery_continuations_keep_video_input_locations",
      "responses_discovery_loaded_async_function_and_custom_continue_once",
  });
}
