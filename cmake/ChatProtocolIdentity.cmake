# Embed source identity without Git state, runtime probes, or model access.
include_guard(GLOBAL)
include(${CMAKE_CURRENT_LIST_DIR}/StructuredOutput.cmake)
get_filename_component(Q4T_PROTOCOL_ROOT "${CMAKE_CURRENT_LIST_DIR}/.." ABSOLUTE)
set(protocol_inputs
  include/q4t/server/speech_request.h
  src/server/speech_request.cpp
  include/q4t/server/voice_request.h
  include/q4t/server/voice_verification.h
  include/q4t/server/voice_api.h
  include/q4t/server/voice_registry.h
  src/server/voice_request.cpp
  src/server/voice_language.cpp
  src/server/voice_verification.cpp
  src/server/voice_api.cpp
  src/server/voice_registry.cpp
  src/server/chat_audio_output.cpp
  include/q4t/server/chat_audio_output.h
  include/q4t/server/chat_plan_error.h
  src/server/chat_audio_history.cpp
  include/q4t/server/chat_audio_history.h
  src/server/chat_audio_synthesis.cpp
  include/q4t/audio/pcm_output.h
  src/audio/pcm_output.cpp
  include/q4t/audio/speech_tempo.h
  src/audio/speech_tempo.cpp
  include/q4t/audio/separator_tracks.h
  src/audio/separator_tracks.cpp
  include/q4t/audio/separator_config.h
  include/q4t/audio/separator_layout.h
  include/q4t/audio/separator_model.h
  include/q4t/audio/separator_resample.h
  include/q4t/server/separator_assets.h
  include/q4t/server/separator_service.h
  include/q4t/server/overlapping_output.h
  src/audio/separator_config.cpp
  src/audio/separator_layout.cpp
  src/audio/separator_model.cu
  src/audio/separator_resample.cpp
  src/server/separator_assets.cpp
  src/server/separator_service.cpp
  src/server/chat_separator_backend.cpp
  src/server/chat_separator_execution.cpp
  src/server/overlapping_output.cpp
  include/q4t/server/speaker_reference.h
  src/server/chat_speaker_backend.cpp
  src/server/chat_speaker_execution.cpp
  src/server/chat_speaker_turns.cpp
  src/server/speaker_reference.cpp
  include/q4t/audio/diarization.h
  include/q4t/audio/speaker_config.h
  include/q4t/audio/speaker_features.h
  include/q4t/audio/tts_speaker_features.h
  src/audio/tts_speaker_features.cpp
  include/q4t/audio/tts_speaker_layout.h
  src/audio/tts_speaker_layout.cpp
  include/q4t/audio/tts_speaker_model.h
  src/audio/tts_speaker_model.cu
  include/q4t/audio/speaker_layout.h
  include/q4t/audio/speaker_model.h
  include/q4t/server/diarized_output.h
  include/q4t/server/speaker_assets.h
  include/q4t/server/speaker_service.h
  src/audio/diarization.cpp
  src/audio/speaker_config.cpp
  src/audio/speaker_features.cpp
  src/audio/speaker_layout.cpp
  src/audio/speaker_model.cu
  src/server/diarized_output.cpp
  src/server/speaker_assets.cpp
  src/server/speaker_service.cpp
  include/q4t/server/asr_chunk_output.h
  src/server/asr_chunk_output.cpp
  include/q4t/audio/vad.h
  src/audio/vad.cpp
  include/q4t/audio/vad_chunks.h
  src/audio/vad_chunks.cpp
  include/q4t/server/vad_assets.h
  src/server/vad_assets.cpp
  include/q4t/server/asr_request.h
  include/q4t/server/chat_audio_inputs.h
  include/q4t/server/audio_transcript.h
  src/server/audio_transcript.cpp
  src/server/chat_audio_inputs.cpp
  src/server/chat_audio_execution.cpp
  src/server/asr_request.cpp
  include/q4t/server/asr_response.h
  include/q4t/server/asr_stream_state.h
  src/server/asr_stream_state.cpp
  include/q4t/server/asr_stream_output.h
  src/server/asr_stream_output.cpp
  include/q4t/server/asr_stream_input.h
  src/server/asr_stream_input.cpp
  include/q4t/server/realtime_asr_policy.h
  src/server/realtime_asr_policy.cpp
  include/q4t/server/realtime_transcript_history.h
  src/server/realtime_transcript_history.cpp
  include/q4t/server/realtime_conversation.h
  src/server/realtime_conversation.cpp
  include/q4t/server/native_chat_generation.h
  src/server/native_chat_generation.cpp
  include/q4t/server/realtime_response_output.h
  src/server/realtime_response_output.cpp
  include/q4t/server/realtime_conversation_session.h
  src/server/realtime_conversation_session.cpp
  include/q4t/server/realtime_trace.h
  include/q4t/server/realtime_trace_store.h
  include/q4t/server/realtime_trace_session.h
  include/q4t/server/realtime_trace_api.h
  src/server/realtime_trace.cpp
  src/server/realtime_trace_store.cpp
  src/server/realtime_trace_session.cpp
  src/server/realtime_trace_api.cpp
  src/server/realtime_trace_events.cpp
  src/server/realtime_wire_shape.cpp
  src/server/realtime_translation.cpp
  src/server/realtime_translation_session.cpp
  include/q4t/server/realtime_translation.h
  include/q4t/server/realtime_translation_session.h
  src/server/chat_realtime_stream.cpp
  include/q4t/server/asr_alignment_output.h
  src/server/asr_response.cpp
  src/io/deflate.cpp
  include/q4t/io/deflate.h
  src/server/asr_statistics.cpp
  include/q4t/server/asr_statistics.h
  src/server/asr_alignment_output.cpp
  src/server/chat_asr_alignment.cpp
  src/server/chat_audio_translation.cpp
  src/server/chat_asr.cpp
  src/server/chat_realtime.cpp
  src/server/chat_asr_execution.cpp
  include/q4t/audio/asr_config.h
  src/audio/asr_config.cpp
  src/audio/asr_config_internal.h
  include/q4t/audio/aligner_config.h
  src/audio/aligner_config.cpp
  include/q4t/trace/sha256.h
  src/trace/sha256.cpp
  include/q4t/audio/asr_layout.h
  src/audio/asr_layout.cpp
  src/audio/asr_layout_internal.h
  include/q4t/audio/aligner_layout.h
  src/audio/aligner_layout.cpp
  include/q4t/audio/aligner_model.h
  include/q4t/audio/aligner_postprocess.h
  src/audio/aligner_postprocess.cpp
  src/audio/word_break.h
  src/audio/word_break.cpp
  src/audio/word_break_data.inc
  include/q4t/audio/asr_model.h
  src/audio/asr_model.cu
  include/q4t/audio/features.h
  src/audio/features.cpp
  src/audio/noise_fft.cpp
  src/audio/noise_reduction.cpp
  src/audio/stream_resample.cpp
  src/audio/noise_fft.h
  include/q4t/audio/noise_reduction.h
  include/q4t/audio/session_duration.h
  include/q4t/audio/stream_resample.h
  include/q4t/runtime/prefill_kernels.h
  include/q4t/model/linear.h
  src/model/full_attention.cu
  src/model/qsa_ordered_row.cuh
  src/model/qsa_prefill_pipeline.cuh
  src/model/linear_attention.cu
  src/model/hyperconnection.cu
  src/quant/moe_gemm.cu
  include/q4t/server/moderation_options.h
  include/q4t/server/chat_moderation.h
  src/server/chat_moderation.cpp
  include/q4t/text/voice_consent.h
  src/text/voice_consent.cpp
  include/q4t/text/unicode.h
  include/q4t/text/unicode_data.h
  src/text/unicode.cpp
  include/q4t/text/pretokenizer.h
  include/q4t/text/tokenizer.h
  src/text/tokenizer.cpp
  include/q4t/server/model_catalog.h
  include/q4t/server/generation_style.h
  src/server/model_catalog.cpp
  include/q4t/server/completion_plan.h
  src/server/completion_plan.cpp
  include/q4t/server/completion_response.h
  src/server/completion_response.cpp
  include/q4t/server/responses_output.h
  src/server/responses_output.cpp
  include/q4t/server/responses_input.h
  src/server/responses_input.cpp
  src/server/responses_computer.h
  src/server/responses_computer.cpp
  include/q4t/server/tool_result_schema.h
  src/server/tool_result_schema.cpp
  src/server/program_worker.cpp
  src/server/responses_program.cpp
  src/server/responses_program_plan.cpp
  src/server/responses_program_output.cpp
  src/server/responses_program_execution.cpp
  include/q4t/server/responses_program.h
  src/server/program_vm.cpp
  src/server/program_vm.h
  include/q4t/server/responses_python.h
  include/q4t/server/program_worker.h
  src/server/native_python.cpp
  src/server/native_python.h
  src/server/python_guest.h
  src/server/native_shell.h
  src/server/program_shell.h
  src/server/shell_authority.h
  src/server/container_tool_credentials.h
  src/server/eval_meteor.h
  src/server/eval_meteor.cpp
  src/server/meteor_lower.h
  src/server/meteor_porter.cpp
  src/server/meteor_wordnet.cpp
  third_party/wordnet/meteor-3.0.zlib
  cmake/eval_meteor.h.in
  cmake/NativeProgrammatic.cmake
  third_party/quickjs/SOURCE.json
  include/q4t/server/tool_result_contracts.h
  src/server/tool_result_contracts.cpp
  include/q4t/server/prompt_registry.h
  include/q4t/server/prompt_cache_policy.h
  src/server/prompt_cache_policy.cpp
  include/q4t/server/prompt_cache_diagnostics.h
  src/server/prompt_cache_diagnostics.cpp
  src/server/prompt_internal.h
  src/server/prompt_template.cpp
  src/server/prompt_registry.cpp
  src/server/prompt_api.cpp
  include/q4t/server/responses_plan.h
  include/q4t/server/responses_tokens.h
  include/q4t/server/responses_reasoning.h
  include/q4t/server/access_program.h
  include/q4t/server/moderation.h
  include/q4t/server/moderations_plan.h
  include/q4t/server/moderations_execution.h
  src/server/responses_plan.cpp
  src/server/responses_tokens.cpp
  src/server/responses_summary.cpp
  src/server/responses_reasoning.cpp
  src/server/access_program.cpp
  src/server/moderation.cpp
  src/server/moderations_plan.cpp
  src/server/moderations_execution.cpp
  src/server/chat_moderations.cpp
  src/server/chat_decisions.cpp
  include/q4t/server/embeddings_plan.h
  include/q4t/server/vector_search.h
  include/q4t/server/vector_search_execution.h
  include/q4t/server/responses_file_search.h
  include/q4t/server/responses_agent_tree.h
  include/q4t/server/responses_web_search.h
  include/q4t/server/vector_search_api.h
  src/server/vector_search_plan.cpp
  src/server/vector_search_rank.cpp
  src/server/vector_search_corpus.cpp
  src/server/vector_search_execution.cpp
  src/server/vector_query_rewrite.cpp
  src/server/responses_file_search.cpp
  src/server/responses_agent_tree.cpp
  src/server/responses_agent_execution.cpp
  src/server/responses_automation_execution.cpp
  src/server/responses_web_search.cpp
  src/server/responses_web_context.cpp
  src/server/responses_web_output.cpp
  src/server/responses_web_execution.cpp
  src/server/responses_file_search_output.cpp
  src/server/responses_file_search_execution.cpp
  src/server/responses_file_search_view.cpp
  src/server/responses_file_citations.cpp
  src/server/vector_search_api.cpp
  include/q4t/server/vector_index.h
  include/q4t/server/vector_stores.h
  include/q4t/server/vector_store_api.h
  include/q4t/server/vector_ingestion.h
  include/q4t/server/vector_embedding_execution.h
  include/q4t/server/vector_jobs.h
  src/server/vector_stores_internal.h
  src/server/vector_index.cpp
  src/server/vector_stores_internal.cpp
  src/server/vector_stores.cpp
  src/server/vector_store_files.cpp
  src/server/vector_store_api.cpp
  src/server/vector_store_content.cpp
  src/server/vector_file_page.cpp
  src/server/vector_store_batches.cpp
  src/server/vector_ingestion_state.cpp
  src/server/vector_ingestion.cpp
  src/server/vector_embedding_execution.cpp
  src/server/vector_jobs.cpp
  include/q4t/server/embeddings_execution.h
  include/q4t/server/embedding_metadata.h
  src/server/embeddings_plan.cpp
  src/server/embeddings_execution.cpp
  src/server/embedding_metadata.cpp
  src/server/chat_embeddings.cpp
  src/server/chat_embedding_backend.cpp
  src/server/chat_vector_ingestion.cpp
  src/server/chat_vector_search.cpp
  include/q4t/model/embedding_config.h
  src/model/embedding_config.cpp
  include/q4t/model/embedding_layout.h
  src/model/embedding_layout.cpp
  include/q4t/model/embedding_model.h
  src/model/embedding_model.cu
  include/q4t/server/embedding_assets.h
  src/server/embedding_assets.cpp
  include/q4t/server/model_assets.h
  include/q4t/server/asr_assets.h
  src/server/model_assets_protocol.h
  src/server/model_asset_io.h
  include/q4t/server/auxiliary_resources.h
  src/server/model_assets.cpp
  src/server/asr_assets.cpp
  include/q4t/server/tts_assets.h
  src/server/tts_assets.cpp
  include/q4t/server/tts_service.h
  src/server/tts_service.cpp
  include/q4t/server/speech_weight_upload.h
  include/q4t/server/tts_upload.h
  src/server/tts_upload.cpp
  include/q4t/audio/tts_synthesis.h
  src/audio/tts_synthesis.cpp
  include/q4t/server/aligner_assets.h
  src/server/aligner_assets.cpp
  include/q4t/server/asr_service.h
  src/server/asr_service.cpp
  include/q4t/server/aligner_service.h
  src/server/aligner_service.cpp
  src/server/chat_asr_backend.cpp
  src/server/chat_aligner_backend.cpp
  src/server/chat_vad_backend.cpp
  src/server/chat_aligner_execution.cpp
  include/q4t/model/model.h
  include/q4t/model/model_head.h
  src/model/model_head.cu
  src/server/responses_execution_moderation.cpp
  cmake/NativeCrypto.cmake
  include/q4t/server/native_crypto.h
  src/server/crypto_blocks.h
  src/server/native_crypto.cpp
  include/q4t/server/state_cipher.h
  src/server/state_cipher.cpp
  include/q4t/server/safety_records.h
  include/q4t/server/video_characters.h
  include/q4t/server/state_key_admin.h
  src/server/state_key_admin.cpp
  src/server/state_key_cli.cpp
  src/server/state_retention_cli.cpp
  include/q4t/server/responses_crypto.h
  src/server/responses_crypto.cpp
  include/q4t/server/responses_compaction.h
  src/server/responses_compaction.cpp
  src/server/responses_json.h
  include/q4t/model/sequence.h
  include/q4t/runtime/model_health.h
  include/q4t/server/service_health.h
  include/q4t/server/owned_mps_client.h
  include/q4t/ple/page_reader.h
  include/q4t/ple/ple_embedding.h
  src/ple/page_reader.cpp
  src/ple/ple_embedding.cpp
  src/server/chat_health.cpp
  include/q4t/model/vision_positions.h
  include/q4t/vision/configuration.h
  include/q4t/server/client_identity.h
  include/q4t/server/client_policy.h
  include/q4t/server/client_policy_admin.h
  include/q4t/server/client_rate_state.h
  include/q4t/server/client_request.h
  src/server/client_policy.cpp
  src/server/client_policy_admin.cpp
  src/server/client_rate_state.cpp
  src/server/client_request.cpp
  include/q4t/runtime/device_memory.h
  include/q4t/runtime/allocation_quota.h
  include/q4t/runtime/cuda_allocation_quota.h
  src/runtime/cuda_allocation_quota.cpp
  src/runtime/cuda_quota_backend.h
  include/q4t/server/cuda_quota_policy.h
  include/q4t/server/cuda_quota_metrics.h
  include/q4t/vision/vision.h
  include/q4t/vision/processor.h
  include/q4t/vision/timing.h
  include/q4t/vision/forward_timing.h
  include/q4t/vision/forward_timing_core.h
  include/q4t/vision/media_plan.h
  src/vision/media_plan.cpp
  include/q4t/server/media_cache.h
  include/q4t/server/session_media.h
  src/server/media_cache.cpp
  include/q4t/server/media_admission.h
  src/server/media_admission.cpp
  src/vision/vision.cu
  src/vision/processor.cpp
  include/q4t/vision/webp.h
  src/vision/webp_internal.h
  src/vision/webp_tables.h
  src/vision/webp.cpp
  src/vision/webp_lossless.cpp
  src/vision/webp_keyframe.cpp
  src/vision/webp_scale.cpp
  src/vision/raster.cpp
  src/vision/raster_gif.cpp
  src/vision/raster_jpeg.cpp
  src/vision/raster_png.cpp
  include/q4t/vision/raster.h
  src/vision/raster_internal.h
  src/vision/png_crc.h
  cmake/CudaCleanupBoundary.cmake
  include/q4t/runtime/cleanup_policy.h
  include/q4t/runtime/reservation_owner.h
  include/q4t/runtime/startup_reservation.h
  src/runtime/startup_reservation.cpp
  src/model/model_owner.cpp
  src/model/model.cu
  src/mtp/mtp.cu
  include/q4t/server/device_memory.h
  src/server/cuda_memory_backend.h
  src/server/chat_device_memory.cpp
  include/q4t/runtime/system_memory.h
  include/q4t/server/startup_admission.h
  src/runtime/system_memory.cpp
  include/q4t/server/memory_admission.h
  src/server/memory_admission.cpp
  src/server/chat_memory.cpp
  src/main.cpp
  include/q4t/server/serve_diagnostics.h
  src/server/serve_diagnostics.cpp
  include/q4t/server/grammar_process.h
  src/server/grammar_process.cpp
  include/q4t/server/worker_io_budget.h
  src/server/worker_io_broker.h
  src/server/worker_io_broker.cpp
  include/q4t/server/cache_io.h
  include/q4t/server/cache_health.h
  src/server/cache_io.cpp
  src/server/prefix_hash.h
  src/server/prefix_bf16.h
  src/server/prefix_checkpoints.h
  src/server/prefix_readback.h
  src/server/cache_protocol.h
  src/server/cache_worker.cpp
  include/q4t/server/session_cache.h
  src/server/session_cache.cpp
  include/q4t/server/object_store.h
  src/server/object_store.cpp
  src/server/object_worker.cpp
  include/q4t/server/object_retention.h
  src/server/object_retention.cpp
  include/q4t/server/multipart.h
  src/server/multipart.cpp
  include/q4t/server/binary_store.h
  src/server/binary_store.cpp
  src/server/input_snapshot.cpp
  src/server/application_payload.cpp
  src/server/input_snapshot_bindings.cpp
  include/q4t/server/input_snapshot_bindings.h
  include/q4t/server/input_snapshot.h
  include/q4t/server/application_payload.h
  include/q4t/server/uploads.h
  src/server/uploads.cpp
  include/q4t/server/batch_input.h
  src/server/batch_input.cpp
  include/q4t/server/batch_state.h
  src/server/batch_state.cpp
  src/server/batch_results.cpp
  src/server/batch_finalization.cpp
  include/q4t/server/batch_finalization.h
  src/server/batch_usage.cpp
  src/server/batch_response_link.cpp
  include/q4t/server/batch_usage.h
  include/q4t/server/actual_usage.h
  include/q4t/server/actual_usage_step.h
  include/q4t/server/batch_response_link.h
  include/q4t/server/batch_checkpoint.h
  src/server/batch_checkpoint.cpp
  include/q4t/server/batch_budget.h
  src/server/batch_budget.cpp
  include/q4t/server/batch_quota.h
  src/server/batch_quota.cpp
  include/q4t/server/batch_preparation.h
  src/server/batch_preparation.cpp
  include/q4t/server/batch_execution.h
  src/server/batch_execution.cpp
  include/q4t/server/batch_validation.h
  src/server/batch_validation.cpp
  include/q4t/server/application_owner.h
  src/server/application_owner.cpp
  include/q4t/server/batch_jobs.h
  src/server/batch_jobs.cpp
  include/q4t/server/batch_api.h
  src/server/batch_api.cpp
  include/q4t/server/file_input.h
  src/server/file_input.cpp
  src/server/file_image.cpp
  include/q4t/server/file_webp.h
  include/q4t/server/file_video.h
  include/q4t/server/file_audio.h
  include/q4t/server/speech_encode.h
  include/q4t/server/speech_codec_stream.h
  include/q4t/io/base64.h
  include/q4t/server/speech_output.h
  src/server/speech_output.cpp
  src/server/chat_tts_backend.cpp
  src/server/chat_tts_execution.cpp
  src/server/chat_speech.cpp
  src/server/chat_speech_prompt.cpp
  src/server/chat_voice_backend.cpp
  src/server/chat_voice_execution.cpp
  src/server/chat_voice_evidence.cpp
  src/server/chat_voices.cpp
  src/server/chat_voice_design.cpp
  src/server/speech_codec_stream_protocol.h
  src/server/speech_codec_stream.cpp
  src/server/speech_codec_stream_worker.cpp
  src/server/speech_encode_protocol.h
  src/server/file_audio_protocol.h
  src/server/file_audio.cpp
  src/server/file_audio_worker.cpp
  src/server/speech_encode.cpp
  src/server/speech_encode_worker.cpp
  src/server/speech_flac.cpp
  src/server/speech_flac.h
  src/server/media_codec_runtime.h
  src/server/file_webp_protocol.h
  src/server/file_webp.cpp
  src/server/file_video.cpp
  src/server/file_video_worker.cpp
  src/server/file_video_sandbox.cpp
  src/server/file_video_protocol.h
  src/server/file_video_container.h
  src/server/file_video_geometry.h
  src/server/file_video_orientation.h
  src/server/file_video_affine.h
  src/server/file_video_clipping.h
  src/server/file_video_region.h
  src/server/file_video_integer.h
  src/server/file_video_layers.h
  src/server/file_video_layer_record.h
  src/server/file_video_transfer.h
  src/server/file_video_projective.h
  src/server/file_webp_worker.cpp
  include/q4t/server/file_image.h
  include/q4t/server/file_fetch.h
  include/q4t/server/web_search.h
  include/q4t/server/web_index.h
  include/q4t/server/shell_network.h
  include/q4t/server/web_execution.h
  src/server/web_page_internal.h
  src/server/web_search_contract.cpp
  src/server/web_search_fetch.cpp
  src/server/web_search_rank.cpp
  src/server/web_page_html.cpp
  src/server/web_page_worker.cpp
  src/server/web_page_record.cpp
  src/server/web_index.cpp
  src/server/web_policy.cpp
  src/server/web_provider.h
  src/server/web_provider.cpp
  src/server/web_execution.cpp
  src/server/file_fetch_internal.h
  src/server/file_fetch.cpp
  src/server/file_fetch_policy.cpp
  src/server/file_fetch_http.cpp
  src/server/sip_webhook.cpp
  src/server/webhook_transport.cpp
  src/server/eval_report.cpp
  src/server/eval_runs.cpp
  src/server/eval_runs.h
  src/server/eval_run_state.h
  src/server/eval_dispatcher.cpp
  include/q4t/server/eval_dispatcher.h
  src/server/eval_sampling.cpp
  src/server/eval_tool_credentials.cpp
  src/server/eval_trajectory.cpp
  src/server/eval_sampling.h
  src/server/eval_tool_credentials.h
  src/server/eval_trajectory.h
  src/server/eval_stored_inputs.cpp
  src/server/eval_similarity.cpp
  src/server/eval_execution.cpp
  src/server/eval_model_grading.h
  src/server/eval_model_grading.cpp
  src/server/eval_grading.cpp
  src/server/eval_grading.h
  src/server/evals.cpp
  src/server/chatkit_sessions.cpp
  src/server/chatkit_client.cpp
  src/server/chatkit_attachments.cpp
  src/server/chatkit_transcription.cpp
  src/server/chatkit_attachments.h
  src/server/chatkit_thread_state.cpp
  src/server/chatkit_workflow.cpp
  src/server/chatkit_retry.cpp
  src/server/chatkit_actions.cpp
  src/server/chatkit_widget_stream.cpp
  src/server/chatkit_structured.cpp
  src/server/chatkit_generation_stream.h
  src/server/chatkit_thread_state.h
  src/server/chatkit_workflow.h
  src/server/chatkit_retry.h
  src/server/chatkit_actions.h
  src/server/chatkit_widget_stream.h
  src/server/chatkit_structured.h
  src/server/chatkit_threads.cpp
  src/server/chatkit_credentials.cpp
  src/server/chatkit_credentials.h
  src/server/safety_records.cpp
  src/server/video_characters.cpp
  src/server/safety_cli.cpp
  src/server/webhook_registry.cpp
  src/server/webhook_keys.cpp
  src/server/webhook_events.cpp
  src/server/webhook_dispatcher.cpp
  include/q4t/server/webhook_dispatcher.h
  src/server/webhook_events.h
  src/server/webhook_keys.h
  include/q4t/server/live_worker.h
  src/service/live_worker_exec.cpp
  src/server/sip_service.cpp
  src/server/sip_child.cpp
  src/server/sip_child.h
  include/q4t/server/sip_call_limits.h
  include/q4t/server/sip_refer_target.h
  include/q4t/server/sip_service.h
  include/q4t/server/sip_webhook.h
  include/q4t/server/mcp_transport.h
  include/q4t/server/mcp_policy.h
  include/q4t/server/mcp_tunnel.h
  include/q4t/server/mcp_tunnel_agent.h
  include/q4t/server/mcp_content.h
  src/server/mcp_content.cpp
  src/server/mcp_projection.cpp
  include/q4t/server/responses_mcp.h
  src/server/responses_mcp.cpp
  include/q4t/server/responses_mcp_state.h
  include/q4t/server/responses_mcp_media.h
  src/server/responses_mcp_state.cpp
  src/server/responses_mcp_output.cpp
  include/q4t/server/responses_mcp_binding.h
  src/server/responses_mcp_binding.cpp
  src/server/responses_mcp_preparation.cpp
  src/server/responses_mcp_media.cpp
  src/server/responses_execution_mcp_media.cpp
  src/server/responses_mcp_execution.cpp
  src/server/mcp_transport_internal.h
  src/server/mcp_tunnel_transport_internal.h
  src/server/mcp_sse_internal.h
  src/server/mcp_tunnel_agent_internal.h
  src/server/mcp_http.cpp
  src/server/mcp_policy.cpp
  src/server/mcp_provider_internal.h
  src/server/mcp_provider.cpp
  src/server/mcp_provider_calendar.cpp
  src/server/mcp_provider_time.cpp
  src/server/mcp_provider_common.cpp
  src/server/mcp_provider_drive.cpp
  src/server/mcp_provider_drive_lro.cpp
  src/server/mcp_provider_gmail.cpp
  src/server/mcp_provider_mail.cpp
  src/server/mcp_provider_graph.cpp
  src/server/mcp_provider_graph_cursor.cpp
  src/server/mcp_provider_outlook.cpp
  src/server/mcp_provider_teams.cpp
  src/server/mcp_provider_sharepoint.cpp
  src/server/mcp_provider_dropbox.cpp
  src/server/mcp_provider_graph.h
  src/server/mcp_provider_common.h
  src/server/mcp_provider_mail.h
  src/server/mcp_tunnel.cpp
  src/server/mcp_tunnel_api.cpp
  src/server/mcp_tunnel_transport.cpp
  src/server/mcp_tunnel_agent_http.cpp
  src/server/mcp_tunnel_agent.cpp
  src/server/mcp_tunnel_agent_config.cpp
  src/server/mcp_transport.cpp
  src/server/remote_http_internal.h
  include/q4t/server/file_document.h
  src/server/file_document.cpp
  include/q4t/server/file_document_worker.h
  src/server/file_document_worker.cpp
  include/q4t/server/skill_worker.h
  src/server/skill_manifest.h
  src/server/skill_yaml.h
  src/server/skill_bundle.h
  src/server/skill_manifest.cpp
  src/server/skill_yaml.cpp
  src/server/skill_bundle.cpp
  src/server/skill_worker.cpp
  include/q4t/server/skills.h
  src/server/skills.cpp
  include/q4t/server/skill_upload.h
  src/server/skill_upload.cpp
  src/server/file_document_sandbox.cpp
  src/server/file_package.h
  src/server/file_package.cpp
  src/io/inflate.cpp
  src/io/zip_bzip2.cpp
  src/io/zip_lzma.cpp
  src/io/zip_ppmd.cpp
  src/io/zip_zstd.cpp
  include/q4t/io/zip_decode.h
  src/server/file_zip.cpp
  include/q4t/io/inflate.h
  src/server/file_zip.h
  src/server/markup_text.h
  src/server/markup_text.cpp
  src/server/file_office.h
  src/server/file_office_internal.h
  src/server/file_office.cpp
  src/server/file_office_common.cpp
  src/server/file_office_xml.cpp
  src/server/file_office_text.cpp
  src/server/file_office_sheet.cpp
  src/server/file_office_odf.cpp
  src/server/file_rtf.h
  src/server/file_rtf_encoding.h
  src/server/file_rtf.cpp
  src/server/file_rtf_encoding.cpp
  include/q4t/server/file_legacy.h
  src/server/file_legacy_protocol.h
  src/server/file_legacy_workspace.h
  src/server/file_legacy.cpp
  src/server/file_legacy_worker.cpp
  src/server/file_legacy_workspace.cpp
  src/server/file_legacy_sandbox.cpp
  include/q4t/server/file_extract.h
  src/server/file_extract.cpp
  src/server/file_snapshot.cpp
  src/server/file_expansion.cpp
  src/server/file_input_policy.cpp
  src/server/chat_file_inputs.cpp
  src/server/chat_web_search.cpp
  include/q4t/server/chat_web_search.h
  include/q4t/server/chat_file_inputs.h
  src/server/model_preparation.cpp
  include/q4t/server/model_preparation.h
  src/server/chat_model_step.cpp
  src/server/chat_model_step.h
  include/q4t/server/file_expansion.h
  include/q4t/server/file_input_policy.h
  include/q4t/server/file_snapshot.h
  include/q4t/server/file_source.h
  src/server/file_source.cpp
  cmake/NativeDocuments.cmake
  cmake/NativeVideo.cmake
  include/q4t/server/file_pdf.h
  src/server/file_pdf.cpp
  src/server/file_pdf_protocol.h
  src/server/file_pdf_worker.cpp
  src/server/file_pdf_sandbox.cpp
  include/q4t/server/files.h
  include/q4t/server/file_limits.h
  src/server/files.cpp
  include/q4t/server/files_http.h
  src/server/file_write.h
  src/server/files_http.cpp
  src/server/object_protocol.h
  src/server/response_checkpoint.h
  include/q4t/server/responses_state.h
  src/server/responses_state.cpp
  include/q4t/server/responses_execution.h
  src/server/responses_execution.cpp
  src/server/responses_execution_files.cpp
  src/server/responses_execution_compaction.cpp
  include/q4t/server/responses_api.h
  src/server/responses_api.cpp
  include/q4t/server/responses_owner.h
  src/server/responses_owner.cpp
  include/q4t/service/guardian_process.h
  src/service/guardian_process.cpp
  include/q4t/server/application_query.h
  src/server/application_query.cpp
  include/q4t/server/conversation_state.h
  src/server/conversation_state.cpp
  src/server/stored_read.h
  include/q4t/server/stored_write.h
  src/server/stored_write.cpp
  include/q4t/server/conversation_api.h
  include/q4t/server/application_routes.h
  include/q4t/server/object_store_options.h
  src/server/object_store_options.cpp
  src/server/conversation_api.cpp
  include/q4t/server/chat_storage.h
  src/server/chat_storage.cpp
  src/server/chat_storage_options.cpp
  include/q4t/server/responses_item_shape.h
  src/server/responses_item_shape.cpp
  src/server/contracts/openai_item_types_v1.json
  cmake/responses_item_types.h.in
  include/q4t/server/realtime_shape.h
  src/server/contracts/openai_realtime_types_v1.json
  cmake/realtime_types.h.in
  include/q4t/server/live_shape.h
  include/q4t/server/live_configuration.h
  include/q4t/server/live_media_policy.h
  include/q4t/server/live_media_call.h
  include/q4t/server/live_sideband.h
  include/q4t/server/live_media_process.h
  include/q4t/server/live_responses_settings.h
  include/q4t/server/live_responses_validation.h
  include/q4t/server/live_responses_turn.h
  include/q4t/server/local_shell_history.h
  include/q4t/server/live_responses_execution.h
  include/q4t/server/responses_websocket.h
  include/q4t/server/responses_websocket_session.h
  include/q4t/server/responses_websocket_steering.h
  include/q4t/server/live_responses_delegate.h
  include/q4t/server/live_decision_items.h
  include/q4t/server/live_decision_execution.h
  include/q4t/server/live_decision_delegate.h
  include/q4t/server/live_recording.h
  include/q4t/server/live_recording_store.h
  src/server/live_configuration.cpp
  src/server/live_media_policy.cpp
  src/server/live_media_call.cpp
  src/server/realtime_media_call.cpp
  src/server/translation_media_call.cpp
  src/server/realtime_client_ticket.cpp
  src/server/managed_chatkit_key.cpp
  src/server/managed_chatkit_key.h
  src/server/realtime_client_secrets.cpp
  src/server/realtime_webrtc_request.cpp
  src/server/realtime_call_pcm.cpp
  src/server/realtime_media_call.h
  src/server/translation_media_call.h
  include/q4t/server/realtime_client_ticket.h
  include/q4t/server/realtime_client_secrets.h
  src/server/realtime_webrtc_request.h
  src/server/realtime_call_pcm.h
  src/server/live_sideband.cpp
  src/server/live_media_process.cpp
  include/q4t/service/public_address.h
  src/server/sip_outbound_call.cpp
  src/server/sip_outbound_call.h
  src/server/sip_outbound_request.h
  src/server/sip_outbound_request.cpp
  src/server/live_responses_settings.cpp
  src/server/sip_control_contract.h
  src/server/live_responses_validation.cpp
  src/server/live_responses_turn.cpp
  src/server/live_responses_execution.cpp
  src/server/live_responses_delegate.cpp
  src/server/live_decision_items.cpp
  src/server/live_decision_execution.cpp
  src/server/live_decision_delegate.cpp
  src/server/live_recording.cpp
  src/server/live_recording_store.cpp
  include/q4t/server/live_session.h
  src/server/live_session.cpp
  include/q4t/server/live_session_pump.h
  src/server/live_session_pump.cpp
  include/q4t/server/live_audio_input.h
  src/server/live_audio_input.cpp
  include/q4t/server/live_audio_output.h
  src/server/live_audio_output.cpp
  include/q4t/server/live_audio_fixture.h
  src/server/live_audio_fixture.cpp
  include/q4t/server/live_frontend_work.h
  src/server/live_frontend_work.cpp
  include/q4t/server/live_frontend.h
  src/server/live_frontend.cpp
  include/q4t/server/live_client_context.h
  src/server/live_client_context.cpp
  include/q4t/server/live_native_backend.h
  src/server/live_native_backend.cpp
  src/server/contracts/openai_live_types_v1.json
  cmake/live_types.h.in
  cmake/decision_types.h.in
  src/server/contracts/openai_decision_types_v1.json
  src/server/contracts/openai_multi_agent_types_v1.json
  cmake/multi_agent_types.h.in
  src/server/contracts/openai_vault_credential_types_v1.json
  cmake/vault_credential_types.h.in
  src/server/contracts/openai_environment_types_v1.json
  cmake/environment_types.h.in
  include/q4t/server/agent_environment.h
  include/q4t/server/agent_environment_preparer.h
  src/server/agent_environment_template.cpp
  src/server/agent_environment_definition.cpp
  src/server/agent_environment_config.cpp
  src/server/agent_environment.cpp
  src/server/agent_environment_preparer.cpp
  src/server/agent_environment_files.cpp
  src/server/agent_environment_workspace.cpp
  src/server/agent_workspace_copy.cpp
  src/server/agent_workspace_copy.h
  src/server/agent_artifact_capture.cpp
  src/server/agent_artifact_http.cpp
  src/server/agent_environment_bindings.h
  src/server/agent_environment_journal.h
  src/server/agent_environment_internal.h
  src/server/agent_artifact_internal.h
  src/server/vault_credential_internal.h
  src/server/contracts/openai_assistant_types_v1.json
  cmake/assistant_types.h.in
  cmake/skill_types.h.in
  src/server/contracts/openai_skill_types_v1.json
  cmake/container_types.h.in
  src/server/contracts/openai_container_types_v1.json
  include/q4t/server/containers.h
  include/q4t/server/assistant_registry.h
  src/server/assistant_runs_internal.h
  src/server/assistant_threads_internal.h
  src/server/containers_internal.h
  src/server/assistant_registry.cpp
  src/server/containers.cpp
  src/server/container_files.cpp
  src/server/container_execution.cpp
  src/server/responses_python.cpp
  src/server/responses_python_execution.cpp
  src/server/responses_shell_execution.cpp
  src/server/program_shell.cpp
  src/server/container_tool_credentials.cpp
  src/server/shell_network_policy.cpp
  src/server/shell_resource.cpp
  src/server/shell_authority.cpp
  src/server/container_skills.cpp
  src/server/assistant_threads.cpp
  src/server/assistant_run_settings.cpp
  src/server/assistant_run_view.cpp
  src/server/assistant_run_stream.cpp
  src/server/assistant_run_http.cpp
  src/server/assistant_run_admission.cpp
  src/server/assistant_messages.cpp
  src/server/contracts/openai_agent_registration_types_v1.json
  cmake/agent_registration_types.h.in
  src/server/contracts/openai_agent_session_types_v1.json
  cmake/agent_session_types.h.in
  include/q4t/server/agent_session.h
  include/q4t/server/agent_registration.h
  include/q4t/server/agent_vault.h
  src/server/agent_registration.cpp
  src/server/agent_vault.cpp
  src/server/vault_credential_auth.cpp
  src/server/vault_oauth.cpp
  src/server/vault_credential.cpp
  src/server/agent_session.cpp
  src/server/agent_cron.cpp
  src/server/agent_automation_clock.cpp
  src/server/agent_automation_http.cpp
  src/server/agent_automation_tool.cpp
  src/server/agent_session_tool.cpp
  src/server/agent_session_tool.h
  src/server/agent_automation_tool.h
  src/server/agent_automation_dispatcher.cpp
  src/server/agent_automation_dispatcher.h
  src/server/agent_automation_delivery.cpp
  src/server/agent_automation_queue.cpp
  src/server/agent_automation_list.cpp
  src/server/agent_automation_registry.cpp
  src/server/agent_definition_cipher.cpp
  src/server/agent_definition_cipher.h
  src/server/agent_automation_target.cpp
  src/server/agent_automation_internal.h
  include/q4t/server/agent_cron.h
  include/q4t/server/agent_automation.h
  src/server/contracts/openai_automation_types_v1.json
  cmake/automation_types.h.in
  cmake/eval_types.h.in
  include/q4t/server/evals.h
  src/server/contracts/openai_eval_types_v1.json
  cmake/chatkit_types.h.in
  include/q4t/server/chatkit.h
  src/server/contracts/openai_chatkit_types_v1.json
  src/server/contracts/openai_chatkit_browser_input_v1.json
  src/server/contracts/openai_chatkit_browser_output_v1.json
  cmake/webhook_types.h.in
  include/q4t/server/webhook.h
  src/server/contracts/openai_webhook_types_v1.json
  src/server/agent_session_turn.cpp
  src/server/agent_subagent.cpp
  src/server/agent_session_traces.cpp
  src/server/agent_session_mcp.cpp
  src/server/agent_session_internal.h
  src/server/agent_subagent_internal.h
  src/server/agent_session_http.cpp
  src/server/agent_session_cancel.cpp
  src/server/agent_session_settings.cpp
  src/server/agent_session_events.cpp
  include/q4t/server/decision_plan.h
  include/q4t/server/decision_scoring.h
  src/server/decision_plan.cpp
  src/server/decision_scoring.cpp
  src/server/grammar/compiler.cpp
  src/server/grammar/format.cpp
  src/server/grammar/grammar.h
  src/server/grammar/matcher.cpp
  src/server/grammar/program.h
  src/server/grammar/syntax.cpp
  src/server/grammar/syntax.h
  src/server/grammar_worker.cpp
  src/server/grammar_worker_internal.h
  include/q4t/server/abort_reason.h
  include/q4t/server/structured_admission.h
  include/q4t/server/chat_capabilities.h
  include/q4t/server/input_contract.h
  include/q4t/server/chat_contract.h
  include/q4t/server/sampling.h
  include/q4t/server/prediction.h
  include/q4t/server/custom_tools.h
  include/q4t/server/custom_grammar.h
  include/q4t/server/legacy_tools.h
  include/q4t/server/token_logprobs.h
  include/q4t/server/chat_choices.h
  include/q4t/server/chat_plan.h
  include/q4t/server/chat_prompt.h
  include/q4t/server/server_options.h
  include/q4t/server/sequence_admission.h
  include/q4t/server/request_admission.h
  include/q4t/runtime/sequence_capacity.h
  include/q4t/server/thinking_budget.h
  include/q4t/server/text_stop.h
  include/q4t/server/reasoning_options.h
  include/q4t/server/chat_response_parser.h
  include/q4t/server/chat_template.h
  include/q4t/server/refusal_frame.h
  include/q4t/server/chat_tool_history.h
  include/q4t/server/http_response.h
  include/q4t/server/finite_response.h
  include/q4t/server/native_responses_stream.h
  src/server/native_responses_stream.cpp
  src/server/responses_websocket.cpp
  src/server/responses_websocket_session.cpp
  src/server/responses_websocket_steering.cpp
  include/q4t/server/http_request.h
  include/q4t/server/websocket.h
  include/q4t/server/websocket_protocol.h
  include/q4t/server/realtime_duplex_input.h
  src/server/realtime_duplex_input.cpp
  include/q4t/server/realtime_conversation_input.h
  src/server/realtime_conversation_input.cpp
  include/q4t/server/realtime_legacy_credentials.h
  include/q4t/server/realtime_legacy_events.h
  include/q4t/server/realtime_transcription_protocol.h
  include/q4t/server/object_diagnostics.h
  include/q4t/server/realtime_transcription_pump.h
  include/q4t/server/realtime_noise_input.h
  include/q4t/server/realtime_transcription_session.h
  include/q4t/server/realtime_semantic_vad.h
  include/q4t/server/realtime_semantic_turn.h
  include/q4t/server/realtime_semantic_score.h
  include/q4t/server/realtime_vad.h
  include/q4t/server/realtime_audio_export.h
  include/q4t/server/realtime_speech_encoder.h
  src/server/realtime_speech_encoder.cpp
  include/q4t/server/realtime_speech_history.h
  include/q4t/server/realtime_speech_execution.h
  src/server/realtime_speech_history.cpp
  src/server/realtime_speech_execution.cpp
  include/q4t/server/realtime_audio_history.h
  src/server/realtime_audio_history.cpp
  src/server/realtime_audio_export.cpp
  include/q4t/server/realtime_pcm.h
  include/q4t/server/realtime_audio_queue.h
  include/q4t/server/websocket_session.h
  include/q4t/server/http_accept.h
  include/q4t/server/http_framing.h
  include/q4t/server/http_connection.h
  include/q4t/server/http_listener.h
  include/q4t/server/http_observation.h
  include/q4t/server/request_control.h
  include/q4t/server/request_diagnostics.h
  include/q4t/server/request_progress.h
  include/q4t/server/progress_context.h
  include/q4t/runtime/execution_progress.h
  include/q4t/server/progress_transport.h
  src/server/progress_transport.cpp
  include/q4t/server/chat_server.h
  include/q4t/server/request_json.h
  include/q4t/server/request_limits.h
  include/q4t/server/output_schema.h
  include/q4t/server/output_constraints.h
  include/q4t/server/structured_decoder.h
  cmake/StructuredOutput.cmake
  src/server/regex_syntax/decimal.cpp
  src/server/regex_syntax/grammar.cpp
  src/server/regex_syntax/graph.cpp
  src/server/regex_syntax/internal.h
  src/server/regex_syntax/parser.cpp
  src/server/regex_syntax/unicode.cpp
  src/server/regex_syntax/unicode.inc
  src/server/chat_capabilities.cpp
  src/server/input_contract.cpp
  src/server/chat_contract.cpp
  src/server/sampling.cpp
  src/server/prediction.cpp
  src/server/custom_tools.cpp
  src/server/custom_grammar.cpp
  src/server/custom_regex.cpp
  src/server/custom_regex.h
  src/server/legacy_tools.cpp
  src/server/token_logprobs.cpp
  src/server/chat_choices.cpp
  src/server/chat_plan.cpp
  src/server/chat_prompt.cpp
  src/server/chat_preflight.cpp
  src/server/chat_input_tokens.cpp
  src/server/server_options.cpp
  src/server/chat_generation.cpp
  src/server/chat_responses.cpp
  src/server/chat_http.cpp
  src/server/chat_input.cpp
  src/server/chat_metrics.cpp
  src/server/thinking_budget.cpp
  src/server/text_stop.cpp
  src/server/reasoning_options.cpp
  src/server/chat_response_parser.cpp
  src/server/chat_template.cpp
  src/server/chat_tool_history.cpp
  src/server/http_response.cpp
  src/server/finite_response.cpp
  src/server/http_request.cpp
  src/server/websocket.cpp
  src/server/realtime_legacy_credentials.cpp
  src/server/realtime_legacy_events.cpp
  src/server/realtime_transcription_protocol.cpp
  src/server/realtime_transcription_pump.cpp
  include/q4t/server/realtime_session_pump.h
  src/server/realtime_session_pump.cpp
  include/q4t/server/realtime_conversation_pump.h
  src/server/realtime_conversation_pump.cpp
  include/q4t/server/realtime_chat_plan.h
  include/q4t/server/realtime_mcp_definitions.h
  src/server/realtime_mcp_definitions.cpp
  include/q4t/server/realtime_mcp_catalog.h
  include/q4t/server/realtime_mcp_imports.h
  include/q4t/server/realtime_mcp_item.h
  include/q4t/server/realtime_mcp_execution.h
  include/q4t/server/realtime_mcp_calls.h
  include/q4t/server/realtime_mcp_context.h
  include/q4t/server/realtime_mcp_history.h
  src/server/realtime_mcp_catalog.cpp
  src/server/realtime_mcp_imports.cpp
  src/server/realtime_mcp_item.cpp
  src/server/realtime_mcp_execution.cpp
  src/server/realtime_mcp_calls.cpp
  src/server/realtime_mcp_context.cpp
  src/server/realtime_mcp_history.cpp
  include/q4t/server/realtime_prompt_settings.h
  src/server/realtime_prompt_settings.cpp
  include/q4t/server/realtime_file_inputs.h
  src/server/realtime_file_inputs.cpp
  src/server/realtime_chat_plan.cpp
  include/q4t/server/realtime_chat_execution.h
  src/server/realtime_chat_execution.cpp
  src/server/chat_realtime_secrets.cpp
  src/server/chat_realtime_translation.cpp
  src/server/chat_realtime_conversation.cpp
  src/server/chat_live.cpp
  src/server/chat_responses_websocket.cpp
  src/server/chat_live_media.cpp
  src/server/chat_live_sideband.cpp
  src/server/realtime_noise_input.cpp
  src/server/realtime_transcription_session.cpp
  src/server/realtime_semantic_vad.cpp
  src/server/realtime_semantic_turn.cpp
  src/server/realtime_semantic_score.cpp
  src/server/realtime_semantic_session.cpp
  src/server/realtime_vad.cpp
  src/server/realtime_pcm.cpp
  src/server/realtime_audio_queue.cpp
  src/server/websocket_session.cpp
  src/server/chat_server.cpp
  src/server/chat_scheduler.cpp
  src/server/chat_admission.cpp
  src/server/output_schema.cpp
  include/q4t/io/json.h
  src/io/json.cpp
  include/q4t/server/schema_decimal.h
  include/q4t/server/schema_graph.h
  include/q4t/server/schema_prefix.h
  include/q4t/server/schema_receipt.h
  src/server/schema_decimal.cpp
  src/server/schema_graph.cpp
  src/server/schema_prefix.cpp
  src/server/schema_receipt.cpp
  src/server/schema_token_guard.h
  src/server/schema_token_guard.cpp
  src/server/schema_number_grammar.h
  src/server/schema_number_grammar.cpp
  src/server/schema_grammar.h
  src/server/schema_grammar.cpp
  src/server/schema_string.h
  src/server/schema_string.cpp
  src/server/schema_string_grammar.h
  src/server/schema_string_grammar.cpp
  src/server/schema_idna.h
  src/server/schema_idna.cpp
  src/server/schema_idna_data.inc
  src/server/output_constraints.cpp
  src/server/structured_decoder.cpp)
# Stateful execution and recovery also change the public serving contract.
# check_inventory.py rejects an unregistered server source/header.
list(APPEND protocol_inputs
  src/server/chat_server_internal.h
  src/server/responses_jobs.cpp
  src/server/responses_execution_inputs.cpp
  src/server/responses_tool_search.cpp
  src/server/responses_tool_search_execution.cpp
  src/server/session_state.cpp
  src/server/responses_tool_search_output.cpp
  src/server/responses_tool_catalog_history.cpp
  include/q4t/server/scheduler_submission.h
  include/q4t/server/session_state.h
  include/q4t/server/serve_fault.h
  include/q4t/server/session_save_timing.h
  include/q4t/server/responses_tool_search.h
  include/q4t/server/mtp_policy.h
  include/q4t/server/suffix_token_cache.h
  include/q4t/server/suffix_causal.h
  include/q4t/server/lifetime.h
  include/q4t/server/prefix_cache_policy.h
  include/q4t/server/responses_jobs.h)
# Explicit rollback only. A cached OFF value for the former experiment
# must not silently restore a production script dependency on upgrade.
option(Q4T_ENABLE_LEGACY_SHELL
  "Use the previous QuickJS hosted shell and its pinned sidecar" OFF)
if(NOT Q4T_ENABLE_LEGACY_SHELL)
  set(shell_sources
    src/server/shell_action.cpp
    src/server/shell_builtins.cpp
    src/server/shell_language.cpp
    src/server/shell_pattern.cpp
    src/server/shell_commands.cpp
    src/server/shell_filters.cpp
    src/server/shell_workspace.cpp)
  list(APPEND protocol_inputs
    src/server/contracts/shell_help.inc
    src/server/shell_memory.h
    src/server/shell_pattern.h
    src/server/shell_workspace.h)
else()
  set(shell_sources
    src/server/native_shell.cpp)
  list(APPEND protocol_inputs
    src/server/workspace_shell.js
    cmake/workspace_shell.h.in
    src/server/contracts/shell_workspace.sha256)
endif()
list(APPEND protocol_inputs ${shell_sources})
list(TRANSFORM shell_sources PREPEND "${Q4T_PROTOCOL_ROOT}/"
  OUTPUT_VARIABLE Q4T_HOSTED_SHELL_SOURCES)
if(NOT Q4T_ENABLE_LEGACY_SHELL AND NOT Q4T_ENABLE_XGRAMMAR)
  # The shell uses the same Unicode data even without constrained decoding.
  # This file is already part of protocol_inputs in both configurations.
  list(APPEND Q4T_HOSTED_SHELL_SOURCES
    "${Q4T_PROTOCOL_ROOT}/src/server/regex_syntax/unicode.cpp")
endif()
list(SORT protocol_inputs)
set(protocol_manifest "")
set(protocol_sources "{}")
foreach(path IN LISTS protocol_inputs)
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${Q4T_PROTOCOL_ROOT}/${path}")
  file(SHA256 "${Q4T_PROTOCOL_ROOT}/${path}" hash)
  string(APPEND protocol_manifest "${path}:${hash}\n")
  string(JSON protocol_sources SET "${protocol_sources}" "${path}" "\"${hash}\"")
endforeach()
string(SHA256 Q4T_PROTOCOL_SHA256 "${protocol_manifest}")
file(SHA256 "${Q4T_PROTOCOL_ROOT}/src/server/chat_template.cpp"
  Q4T_RENDERER_SHA256)
file(SHA256 "${Q4T_PROTOCOL_ROOT}/src/server/chat_tool_history.cpp"
  Q4T_TOOL_HISTORY_SHA256)
set(fixture "${Q4T_PROTOCOL_ROOT}/tools/evalscope/fixtures/chat_template_cases")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
  "${fixture}.jsonl" "${fixture}.metadata.json")
if(NOT EXISTS "${fixture}.metadata.json" OR NOT EXISTS "${fixture}.jsonl")
  message(FATAL_ERROR "Missing chat template fixtures or their metadata at ${fixture}")
endif()
file(READ "${fixture}.metadata.json" metadata)
string(JSON Q4T_TEMPLATE_REFERENCE_SHA256 ERROR_VARIABLE reference_error
  GET "${metadata}" template_sha256)
string(JSON expected_fixture ERROR_VARIABLE fixture_error
  GET "${metadata}" fixtures_sha256)
string(LENGTH "${Q4T_TEMPLATE_REFERENCE_SHA256}" reference_length)
if(NOT reference_error STREQUAL "NOTFOUND" OR
   NOT fixture_error STREQUAL "NOTFOUND" OR
   NOT reference_length EQUAL 64 OR
   NOT Q4T_TEMPLATE_REFERENCE_SHA256 MATCHES "^[0-9a-f]+$")
  message(FATAL_ERROR "Invalid chat template digest metadata at ${fixture}")
endif()
file(SHA256 "${fixture}.jsonl" Q4T_TEMPLATE_FIXTURE_SHA256)
if(NOT Q4T_TEMPLATE_FIXTURE_SHA256 STREQUAL expected_fixture)
  message(FATAL_ERROR "Chat template fixtures differ from their recorded SHA256 at ${fixture}")
endif()
set(Q4T_CHAT_PROTOCOL_INCLUDE_DIR "${CMAKE_CURRENT_BINARY_DIR}/generated")
configure_file("${CMAKE_CURRENT_LIST_DIR}/chat_protocol_identity.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/chat_protocol_identity.h" @ONLY)
file(CONFIGURE
  OUTPUT "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/chat_protocol_sources.json"
  CONTENT "${protocol_sources}\n" @ONLY)
file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_item_types_v1.json"
  Q4T_ITEM_TYPES)
string(FIND "${Q4T_ITEM_TYPES}" ")q4t_types\"" item_delimiter)
if(NOT item_delimiter EQUAL -1)
  message(FATAL_ERROR "item type graph contains its C++ literal delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/responses_item_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/responses_item_types_data.h" @ONLY)
file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_realtime_types_v1.json"
  Q4T_REALTIME_TYPES)
string(FIND "${Q4T_REALTIME_TYPES}" ")q4t_types\"" realtime_delimiter)
if(NOT realtime_delimiter EQUAL -1)
  message(FATAL_ERROR "realtime type graph contains its C++ literal delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/realtime_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/realtime_types_data.h" @ONLY)

file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_live_types_v1.json"
  Q4T_LIVE_TYPES)
string(FIND "${Q4T_LIVE_TYPES}" ")q4t_types\"" live_delimiter)
if(NOT live_delimiter EQUAL -1)
  message(FATAL_ERROR "live type graph contains its C++ literal delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/live_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/live_types_data.h" @ONLY)

file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_decision_types_v1.json"
  Q4T_DECISION_TYPES)
string(FIND "${Q4T_DECISION_TYPES}" ")q4t_types\"" decision_delimiter)
if(NOT decision_delimiter EQUAL -1)
  message(FATAL_ERROR "decision type graph contains its C++ literal delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/decision_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/decision_types_data.h" @ONLY)
file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_multi_agent_types_v1.json"
  Q4T_MULTI_AGENT_TYPES)
string(FIND "${Q4T_MULTI_AGENT_TYPES}" ")q4t_types\"" multi_agent_delimiter)
if(NOT multi_agent_delimiter EQUAL -1)
  message(FATAL_ERROR "Multi-agent type graph collides with C++ raw string delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/multi_agent_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/multi_agent_types_data.h" @ONLY)

file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_vault_credential_types_v1.json"
  Q4T_VAULT_CREDENTIAL_TYPES)
string(FIND "${Q4T_VAULT_CREDENTIAL_TYPES}" ")q4t_types\"" vault_credential_delimiter)
if(NOT vault_credential_delimiter EQUAL -1)
  message(FATAL_ERROR "Vault credential type graph collides with C++ raw string delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/vault_credential_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/vault_credential_types_data.h" @ONLY)

file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_environment_types_v1.json"
  Q4T_ENVIRONMENT_TYPES)
string(FIND "${Q4T_ENVIRONMENT_TYPES}" ")q4t_types\"" environment_delimiter)
if(NOT environment_delimiter EQUAL -1)
  message(FATAL_ERROR "Environment type graph collides with C++ raw string delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/environment_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/environment_types_data.h" @ONLY)

file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_container_types_v1.json"
  Q4T_CONTAINER_TYPES)
string(FIND "${Q4T_CONTAINER_TYPES}" ")q4t_types\"" container_delimiter)
if(NOT container_delimiter EQUAL -1)
  message(FATAL_ERROR "Container type graph collides with C++ raw string delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/container_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/container_types_data.h" @ONLY)

file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_skill_types_v1.json"
  Q4T_SKILL_TYPES)
string(FIND "${Q4T_SKILL_TYPES}" ")q4t_types\"" skill_delimiter)
if(NOT skill_delimiter EQUAL -1)
  message(FATAL_ERROR "Skill type graph collides with C++ raw string delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/skill_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/skill_types_data.h" @ONLY)

file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_assistant_types_v1.json"
  Q4T_ASSISTANT_TYPES)
string(FIND "${Q4T_ASSISTANT_TYPES}" ")q4t_types\"" assistant_delimiter)
if(NOT assistant_delimiter EQUAL -1)
  message(FATAL_ERROR "Assistant type graph collides with C++ raw string delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/assistant_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/assistant_types_data.h" @ONLY)

file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_automation_types_v1.json"
  Q4T_AUTOMATION_TYPES)
string(FIND "${Q4T_AUTOMATION_TYPES}" ")q4t_types\"" automation_delimiter)
if(NOT automation_delimiter EQUAL -1)
  message(FATAL_ERROR "Agent automation type graph collides with C++ raw string delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/automation_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/automation_types_data.h" @ONLY)
file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_eval_types_v1.json"
  Q4T_EVAL_TYPES)
string(FIND "${Q4T_EVAL_TYPES}" ")q4t_types\"" eval_delimiter)
if(NOT eval_delimiter EQUAL -1)
  message(FATAL_ERROR "Eval type graph collides with C++ raw string delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/eval_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/eval_types_data.h" @ONLY)
file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_chatkit_types_v1.json"
  Q4T_CHATKIT_TYPES)
string(FIND "${Q4T_CHATKIT_TYPES}" ")q4t_types\"" chatkit_delimiter)
file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_chatkit_browser_input_v1.json"
  Q4T_CHATKIT_BROWSER_INPUT)
string(FIND "${Q4T_CHATKIT_BROWSER_INPUT}" ")q4t_types\"" chatkit_browser_delimiter)
if(NOT chatkit_delimiter EQUAL -1 OR NOT chatkit_browser_delimiter EQUAL -1)
  message(FATAL_ERROR "ChatKit type graph collides with C++ raw string delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/chatkit_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/chatkit_types_data.h" @ONLY)
file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_webhook_types_v1.json"
  Q4T_WEBHOOK_TYPES)
string(FIND "${Q4T_WEBHOOK_TYPES}" ")q4t_types\"" webhook_delimiter)
if(NOT webhook_delimiter EQUAL -1)
  message(FATAL_ERROR "Webhook type graph collides with C++ raw string delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/webhook_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/webhook_types_data.h" @ONLY)

file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_agent_registration_types_v1.json"
  Q4T_AGENT_REGISTRATION_TYPES)
string(FIND "${Q4T_AGENT_REGISTRATION_TYPES}" ")q4t_types\"" agent_registration_delimiter)
if(NOT agent_registration_delimiter EQUAL -1)
  message(FATAL_ERROR "Agent registration type graph collides with C++ raw string delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/agent_registration_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/agent_registration_types_data.h" @ONLY)

file(READ "${Q4T_PROTOCOL_ROOT}/src/server/contracts/openai_agent_session_types_v1.json"
  Q4T_AGENT_SESSION_TYPES)
string(FIND "${Q4T_AGENT_SESSION_TYPES}" ")q4t_types\"" agent_session_delimiter)
if(NOT agent_session_delimiter EQUAL -1)
  message(FATAL_ERROR "Agent registration type graph collides with C++ raw string delimiter")
endif()
configure_file("${CMAKE_CURRENT_LIST_DIR}/agent_session_types.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/agent_session_types_data.h" @ONLY)

file(SHA256 "${Q4T_PROTOCOL_ROOT}/third_party/wordnet/meteor-3.0.zlib" wordnet_sha)
if(NOT wordnet_sha STREQUAL "fe649820402b5d695d52527419c0aafd378ecca06591b9cd3418ba3b2121ca9e")
  message(FATAL_ERROR "METEOR WordNet table differs from the pinned corpus")
endif()
# The standalone contract checks also generate these headers with cmake -P.
# Only a project has compilation units to which we can attach source flags.
get_property(q4t_protocol_role GLOBAL PROPERTY CMAKE_ROLE)
if(q4t_protocol_role STREQUAL "PROJECT")
  set_source_files_properties("${Q4T_PROTOCOL_ROOT}/src/server/eval_meteor.cpp"
    PROPERTIES COMPILE_OPTIONS "-ffp-contract=off")
endif()
file(READ "${Q4T_PROTOCOL_ROOT}/third_party/wordnet/meteor-3.0.zlib" Q4T_METEOR_LEXICON HEX)
configure_file("${CMAKE_CURRENT_LIST_DIR}/eval_meteor.h.in"
  "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/eval_meteor.h" @ONLY)
if(Q4T_ENABLE_LEGACY_SHELL)
  file(READ "${Q4T_PROTOCOL_ROOT}/src/server/workspace_shell.js" Q4T_SHELL_BRIDGE)
  file(STRINGS "${Q4T_PROTOCOL_ROOT}/src/server/contracts/shell_workspace.sha256"
    Q4T_SHELL_RUNTIME_DIGEST)
  configure_file("${CMAKE_CURRENT_LIST_DIR}/workspace_shell.h.in"
    "${Q4T_CHAT_PROTOCOL_INCLUDE_DIR}/q4t/server/workspace_shell.h" @ONLY)
endif()
