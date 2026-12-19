#include "q4t/test.h"
#include "q4t/server/program_worker.h"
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
  if (int code = MaybeRunProgramWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunFileDocumentWorker(argc, argv); code >= 0)
    return code;
  if (int code = MaybeRunFileWebpWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunFileVideoWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunFilePdfWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunToolResultWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunObjectWorker(argc, argv); code >= 0) return code;
  return q4t::test::RunTests({
    "batch_background_dead_owner_preserves_legacy_implicit_cap",
    "responses_queued_output_limit_checks_request_snapshot_and_events",
    "batch_recount_keeps_grant_but_defers_current_output_limit",
    "batch_jobs_actual_dead_owner_recounts_without_replaying_started_row",
    "batch_recount_native_frozen_file_prefix_resumes_without_fetch",
    "batch_recount_scope_model_deadline_and_cancel_prevent_publication",
    "batch_jobs_queued_response_default_is_bounded_across_updates",
    "batch_jobs_retry_storage_conflict_but_finish_policy_mismatch",
    "batch_jobs_recovered_file_limit_rejects_only_the_affected_row",
    "batch_jobs_minute_wait_replans_after_actual_policy_update",
    "batch_jobs_minute_wait_cancel_never_reserves_execution_or_starts_row",
    "batch_background_paid_error_survives_original_row_read_timeout",
    "batch_background_submission_failure_does_not_lose_original_http_error",
    "batch_background_actual_lost_start_begin_and_finish_never_resubmit",
    "batch_background_existing_result_waits_for_original_observer_recovery",
    "batch_background_absent_observer_closes_only_proven_missing_submission",
    "batch_background_waits_for_terminal_and_actual_cleanup_before_copy",
    "batch_background_actual_dead_owner_resumes_same_queued_response",
    "batch_background_actual_dead_owner_never_replays_started_or_missing",
    "model_preparation_reports_drain_and_quota_separately",
    "model_preparation_shares_one_rpm_with_primary_and_actual_usage",
    "model_preparation_late_tool_reuses_original_rpm_and_cumulative_usage",
    "model_preparation_measured_audio_charges_partial_work_once",
    "model_preparation_anonymous_tool_audio_extends_the_primary_lease",
    "model_preparation_late_cancel_retains_prior_work_and_prompt_limit",
    "model_preparation_failed_steps_charge_only_admitted_actual_work",
    "model_preparation_budget_cannot_bypass_tpm_prompt_or_public_output",
    "model_preparation_total_exhaustion_does_not_refill_reservation",
    "model_preparation_primary_handoff_requires_current_closed_owned_rate",
    "model_preparation_over_budget_cannot_handoff_or_hide_actual_usage",
    "client_rate_internal_step_preserves_one_rpm_and_charges_actual_input",
    "client_rate_internal_step_rejection_keeps_original_reservation",
    "client_rate_internal_step_legacy_is_bound_and_cumulative",
    "client_rate_internal_step_window_and_freeze_do_not_reset_admission",
    "client_rate_replanned_first_prompt_preserves_rpm_and_actual_work",
    "client_rate_replanned_prompt_preserves_completed_preparation",
    "client_rate_replanned_prompt_rejections_preserve_original_claim",
    "client_rate_replanned_batch_prompt_retains_precharged_envelope",
    "client_rate_replanned_prompt_window_and_freeze_preserve_ownership",
    "client_rate_replanned_prompt_legacy_and_disabled_policy",
    "client_rate_replanned_prompts_compete_atomically_for_same_tpm",
    "client_rate_restart_restores_live_window_and_cumulative_usage",
    "client_rate_restore_is_one_shot_transactional_and_identity_bound",
    "client_rate_restore_allows_appended_slots_and_reduced_limits",
    "batch_preparation_deleted_files_and_previous_restore_after_restart",
    "batch_preparation_csv_store_false_restores_unexecuted_sheet",
    "batch_preparation_original_row_and_scope_are_bound_transactionally",
    "batch_preparation_response_policy_scope_and_frozen_files_are_enforced",
    "batch_inline_input_scope_deadline_binding_and_immutable_page",
    "batch_rate_plan_pending_sheet_retains_original_without_generation",
    "batch_rate_plan_restored_queued_identity_does_not_publish_or_start",
    "batch_rate_plan_failure_keeps_output_and_original_identity",
    "batch_budget_validation_restart_reuses_original_metered_prefix",
    "responses_batch_recovery_real_exit_waits_and_yields_to_online",
    "responses_batch_recovery_minute_wait_cancel_and_original_deadline",
    "responses_batch_recovery_refreshes_policy_and_replans_original_input",
    "responses_batch_recovery_wait_reacquires_data_without_spending_rpm",
    "responses_batch_recovery_unknown_start_refunds_and_never_replays",
    "responses_batch_recovery_missing_admission_waits_and_shutdown_drains",
    "responses_batch_recovery_impossible_window_fails_without_waiting",
    "responses_batch_recovery_invalid_owner_or_budget_never_starts",
  });
}
