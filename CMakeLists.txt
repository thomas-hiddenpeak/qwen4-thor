# Qwen4-Thor — native C++23 (host + device) inference engine for
# Qwen3.8-Flash-Next (qwen4_exp) on Jetson AGX Thor (SM110a).
#
# CMake >= 4.0 is REQUIRED: CMAKE_CUDA_STANDARD 23 maps to nvcc --std=c++23
# only in CMake 4.x's NVIDIA compiler module (3.28/3.31 stop at CUDA20 and
# fail with 'requires the language dialect "CUDA23"'). On this machine:
#   pip install --user --break-system-packages cmake==4.4.3
cmake_minimum_required(VERSION 4.0)

project(
  qwen4-thor
  VERSION 0.1.0
  DESCRIPTION "Qwen3.8-Flash-Next inference engine for Jetson AGX Thor"
  LANGUAGES CXX CUDA)

# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------
option(Q4T_BUILD_TESTS "Build unit tests" ON)
option(Q4T_STARTUP_RESOURCE_PLAN
       "Build the experimental config-derived startup reservation" OFF)

# CUDA architecture. Thor is SM110a. Overridable:
#   -DQ4T_CUDA_ARCHITECTURES=110a
if(NOT DEFINED Q4T_CUDA_ARCHITECTURES)
  set(Q4T_CUDA_ARCHITECTURES "110a" CACHE STRING "CUDA architecture")
endif()

# ---------------------------------------------------------------------------
# Global settings
# ---------------------------------------------------------------------------
# Both host (.cpp) and device (.cu) code are C++23, per the NVIDIA engineer
# recommendation: CUDA 13.3 fully supports C++23 on both sides, and the
# project migrates incrementally (existing .cu code is C++17-compatible, a
# subset of C++23, so it compiles unchanged; new code adopts C++23 features
# as they land).
#
# REQUIREMENT: host compiler must be GCC >= 14. GCC 13 makes nvcc silently
# IGNORE --std=c++23 ("not supported with the configured host compiler"),
# so device C++23 never actually engages. Configure with:
#   cmake -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_CUDA_HOST_COMPILER=g++-14 ...
# (g++-14 from Ubuntu 24.04 apt; noble has no gcc-15).
#
# GCC 14.2 C++23 availability (measured 2026-09-19): std::print,
# std::expected, std::format, ranges, jthread, in-order designated
# initializers all work on host AND device (with --expt-relaxed-constexpr).
# NOT in GCC 14 (need GCC 15): std::mdspan, constexpr std::string.
# Device edge case: OUT-OF-ORDER designated initializers (C++23 P1967R3)
# are rejected by cudafe — use declaration order.
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_CUDA_STANDARD 23)
set(CMAKE_CUDA_STANDARD_REQUIRED ON)

if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

set(CMAKE_CUDA_ARCHITECTURES "${Q4T_CUDA_ARCHITECTURES}")
set(CMAKE_CUDA_FLAGS
    "${CMAKE_CUDA_FLAGS} --expt-relaxed-constexpr -O3")

add_compile_options(-Wall -Wextra)

# The service Guardian's process control remains independently CPU-buildable.
include(cmake/GuardianProcess.cmake)
include(cmake/NativeIngress.cmake)
include(cmake/NativeWebRTC.cmake)
include(cmake/NativeSip.cmake)

# CUDA toolkit headers/libraries for C++ sources that include CUDA runtime.
find_package(CUDAToolkit REQUIRED)
include(cmake/RecoveryProbe.cmake)

# ---------------------------------------------------------------------------
# q4t_ple — PLE n-gram hash + SSD stream (grows as modules land)
# ---------------------------------------------------------------------------
add_library(q4t_ple STATIC
  src/ple/ngram_hash.cpp
  src/ple/ngram_hash_derive.cpp
  src/ple/page_reader.cpp
  src/ple/fp8_convert.cu
  src/ple/ple_embedding.cpp)
target_include_directories(q4t_ple PUBLIC include)
target_link_libraries(q4t_ple PUBLIC CUDA::cudart ${CMAKE_DL_LIBS})

# ---------------------------------------------------------------------------
# q4t_io — file/config/tokenizer IO (safetensors, JSON)
# ---------------------------------------------------------------------------
add_library(q4t_io STATIC
  src/io/json.cpp
  src/io/safetensors.cpp
  src/io/model_config.cpp
  src/io/flash_checkpoint.cpp
  src/io/weight_loader.cpp)
target_include_directories(q4t_io PUBLIC include)
target_link_libraries(q4t_io PUBLIC CUDA::cudart)

# ---------------------------------------------------------------------------
# Native NFC, full case fold and pinned byte-level BPE.
# ---------------------------------------------------------------------------
add_library(q4t_text STATIC src/text/tokenizer.cpp src/text/unicode.cpp
  src/text/voice_consent.cpp)
target_include_directories(q4t_text PUBLIC include)
target_link_libraries(q4t_text PUBLIC q4t_io)

# Word boundaries and all alignment dictionaries are compiled into the engine.
add_library(q4t_alignment_words STATIC src/audio/aligner_postprocess.cpp
  src/audio/word_break.cpp)
target_include_directories(q4t_alignment_words PUBLIC include)
target_link_libraries(q4t_alignment_words PUBLIC q4t_text)

# ---------------------------------------------------------------------------
# q4t_quant — NVFP4 quantization (e2m1/e4m3, swizzle, dequant, act-quant,
#             cuBLASLt W4A4 GEMM)
# ---------------------------------------------------------------------------
add_library(q4t_quant STATIC
  src/quant/dequant.cu
  src/quant/act_quant.cu
  src/quant/moe_weights.cpp
  src/quant/moe_gemm.cu
  src/quant/moe_decode.cu
  src/quant/moe_residency.cpp
  src/quant/lt_cache.cpp)
target_include_directories(q4t_quant PUBLIC include)
target_link_libraries(q4t_quant PUBLIC q4t_io CUDA::cudart CUDA::cublasLt)

# ---------------------------------------------------------------------------
# q4t_model — model layer (hyper-connection backbone, attention, MoE)
# ---------------------------------------------------------------------------
add_library(q4t_trace STATIC
  src/trace/router_trace.cpp
  src/trace/router_collector.cpp src/trace/sha256.cpp)
target_include_directories(q4t_trace PUBLIC include)
target_link_libraries(q4t_trace PUBLIC CUDA::cudart)
target_link_libraries(q4t_quant PUBLIC q4t_trace)
add_executable(q4t_router_trace_check tools/trace/router_trace_check.cpp
  src/trace/router_trace.cpp)
target_include_directories(q4t_router_trace_check PRIVATE include)

set(Q4T_RASTER_SOURCES
  src/io/inflate.cpp
  src/vision/raster.cpp
  src/vision/raster_gif.cpp
  src/vision/raster_jpeg.cpp
  src/vision/raster_png.cpp)
add_library(q4t_model STATIC
  src/audio/vad.cpp
  src/audio/vad_chunks.cpp
  src/audio/asr_config.cpp
  src/audio/tts_config.cpp
  src/audio/pcm_output.cpp
  src/audio/speech_tempo.cpp
  src/audio/tts_layout.cpp
  src/audio/tts_codec_layout.cpp
  src/audio/tts_synthesis_plan.cpp
  src/audio/tts_encoder_layout.cpp
  src/audio/tts_encoder_conv.cu
  src/audio/tts_encoder_dense.cu
  src/audio/tts_encoder.cu
  src/audio/tts_generation.cpp
  src/audio/tts_dense.cu
  src/audio/tts_model.cu
  src/audio/tts_codec_conv.cu
  src/audio/tts_codec_dense.cu
  src/audio/tts_codec.cu
  src/audio/tts_synthesis.cpp
  src/audio/aligner_config.cpp
  src/audio/asr_layout.cpp
  src/audio/aligner_layout.cpp
  src/audio/asr_model.cu
  src/audio/speaker_config.cpp
  src/audio/speaker_layout.cpp
  src/audio/speaker_features.cpp
  src/audio/tts_speaker_features.cpp
  src/audio/tts_speaker_layout.cpp
  src/audio/tts_speaker_model.cu
  src/audio/diarization.cpp
  src/audio/speaker_model.cu
  src/audio/separator_config.cpp
  src/audio/separator_layout.cpp
  src/audio/separator_model.cu
  src/audio/separator_resample.cpp
  src/audio/separator_tracks.cpp
  src/audio/features.cpp
  src/audio/noise_fft.cpp
  src/audio/noise_reduction.cpp
  src/audio/stream_resample.cpp
  src/model/embedding_config.cpp
  src/model/embedding_layout.cpp
  src/model/embedding_model.cu
  src/model/hyperconnection.cu
  src/model/linear_attention.cu
  src/model/full_attention.cu
  src/model/qsa_decode.cu
  src/model/streaming_topk.cu
  src/model/decode_topk.cu
  src/model/short_topk.cu
  src/model/indexer_decode.cu
  src/model/moe.cu
  src/model/ple_layer.cu
  src/model/decoder_layer.cu
  src/model/model_head.cu
  src/model/model.cu
  src/model/model_owner.cpp
  src/model/decode_metadata_upload.cpp
  src/model/metadata_upload_batch.cpp
  src/model/gemv.cu
  src/model/ordered_projection.cu
  src/model/gemv_hc_inject.cu
  src/model/small_m_gemm.cu
  src/mtp/moe_bf16.cu
  src/mtp/mtp.cu
  src/mtp/subset_head.cpp
  src/mtp/suffix_drafter.cpp
  src/vision/vision.cu
  src/vision/media_plan.cpp
  src/vision/processor.cpp
  ${Q4T_RASTER_SOURCES})
target_include_directories(q4t_model PUBLIC include third_party)
target_link_libraries(q4t_model PUBLIC q4t_trace q4t_io q4t_quant q4t_ple CUDA::cudart
                    CUDA::cublasLt)

# Targeted ASR reference replay; optional, never started by ordinary builds.
if(TARGET q4t_text)
  add_executable(q4t_asr_replay EXCLUDE_FROM_ALL
    tools/native_asr/model_replay.cpp)
  target_link_libraries(q4t_asr_replay PRIVATE
    q4t_model q4t_text q4t_runtime)
  target_compile_options(q4t_asr_replay PRIVATE -Wall -Wextra -Werror)
endif()

# Targeted embedding reference replay; no performance acceptance claims.
if(TARGET q4t_text)
  add_executable(q4t_embedding_replay EXCLUDE_FROM_ALL
    tools/native_embedding/model_replay.cpp src/server/embedding_assets.cpp
    src/server/model_assets.cpp
    src/server/grammar_process.cpp src/server/worker_io_broker.cpp
    src/model/embedding_model.cu)
  target_compile_definitions(q4t_embedding_replay PRIVATE Q4T_EMBEDDING_TRACE=1)
  target_link_libraries(q4t_embedding_replay PRIVATE
    q4t_model q4t_text q4t_runtime)
  target_compile_options(q4t_embedding_replay PRIVATE
    $<$<COMPILE_LANGUAGE:CXX>:-Wall;-Wextra;-Werror>
    $<$<COMPILE_LANGUAGE:CUDA>:-Xcompiler=-Wall,-Wextra,-Werror>)
endif()

# Standalone A1 diagnostic: never linked by production q4t_model/serve.
add_library(q4t_moe_replay_gpu STATIC EXCLUDE_FROM_ALL
  tools/verify/moe_replay_gpu.cu)
target_link_libraries(q4t_moe_replay_gpu PUBLIC q4t_model)
add_library(q4t_moe_replay_io STATIC EXCLUDE_FROM_ALL
  tools/verify/moe_replay_io.cpp)
target_link_libraries(q4t_moe_replay_io PUBLIC q4t_trace)
add_executable(q4t_moe_replay_host_tests EXCLUDE_FROM_ALL
  tests/test_main.cpp tests/moe_replay_contract_test.cpp
  tests/moe_replay_io_test.cpp)
target_link_libraries(q4t_moe_replay_host_tests PRIVATE q4t_moe_replay_io)
add_executable(q4t_moe_replay EXCLUDE_FROM_ALL
  tools/verify/moe_replay/main.cpp)
target_link_libraries(q4t_moe_replay PRIVATE q4t_moe_replay_gpu
  q4t_moe_replay_io)
if(TARGET q4t_text)
  add_executable(q4t_moe_real_capture EXCLUDE_FROM_ALL
    tools/verify/moe_replay_real/capture.cpp)
  target_link_libraries(q4t_moe_real_capture PRIVATE q4t_moe_replay_gpu
    q4t_moe_replay_io q4t_text)
  target_link_options(q4t_moe_real_capture PRIVATE
    "-Wl,--wrap=_ZN3q4t5model10MoEForwardEPKtRKNS_5quant15MoEWeightLayoutERKNS0_15MoEExtraWeightsEPtiiPvmSB_mP11CUstream_stPNS_5trace15RouterCollectorEiPKNS3_12MoEResidencyEPNS0_21MoEForwardDiagnosticsE")
  add_executable(q4t_upstream_gdn EXCLUDE_FROM_ALL
    tools/verify/upstream_first_fork/gdn_replay.cu)
  target_link_libraries(q4t_upstream_gdn PRIVATE q4t_model)
  add_executable(q4t_upstream_projection EXCLUDE_FROM_ALL
    tools/verify/upstream_first_fork/projection.cpp)
  target_link_libraries(q4t_upstream_projection PRIVATE q4t_moe_replay_gpu
    q4t_moe_replay_io q4t_text)
  target_link_options(q4t_upstream_projection PRIVATE
    "-Wl,--wrap=_ZN3q4t5model10MoEForwardEPKtRKNS_5quant15MoEWeightLayoutERKNS0_15MoEExtraWeightsEPtiiPvmSB_mP11CUstream_stPNS_5trace15RouterCollectorEiPKNS3_12MoEResidencyEPNS0_21MoEForwardDiagnosticsE")
  add_executable(q4t_upstream_first_fork EXCLUDE_FROM_ALL
    tools/verify/upstream_first_fork/capture.cpp)
  target_link_libraries(q4t_upstream_first_fork PRIVATE q4t_moe_replay_gpu
    q4t_moe_replay_io q4t_text)
  target_link_options(q4t_upstream_first_fork PRIVATE
    "-Wl,--wrap=_ZN3q4t5model10MoEForwardEPKtRKNS_5quant15MoEWeightLayoutERKNS0_15MoEExtraWeightsEPtiiPvmSB_mP11CUstream_stPNS_5trace15RouterCollectorEiPKNS3_12MoEResidencyEPNS0_21MoEForwardDiagnosticsE")
  target_link_options(q4t_upstream_first_fork PRIVATE
    LINKER:--wrap=_ZN3q4t5model19DecoderLayerForwardERKNS0_12DecoderLayerEPKtS5_PtPKiS8_iPvmP11CUstream_stPfS6_iiS8_S8_iS6_PKNS0_11RaggedBatchEiPNS_5trace15RouterCollectorEiiSC_S6_S6_
    LINKER:--wrap=_ZN3q4t5model7Bf16GevEPKtS2_PtiifP11CUstream_st
    LINKER:--wrap=_ZN3q4t5model14Bf16SmallMGemmEPKtS2_PtiiifP11CUstream_st
    LINKER:--wrap=cublasLtMatmul)

endif()



# ---------------------------------------------------------------------------
# q4t_runtime — host-side runtime utilities (memory budget, OOM preflight).
# No CUDA dependency: pure host logic over /proc/meminfo + architecture math.
# ---------------------------------------------------------------------------
add_library(q4t_runtime STATIC src/runtime/memory_budget.cpp
  src/runtime/system_memory.cpp)
target_include_directories(q4t_runtime PUBLIC include)

# ---------------------------------------------------------------------------
# q4t_server — native HTTP/application server with isolated optional backends
# ---------------------------------------------------------------------------
include(cmake/ChatProtocolIdentity.cmake)
add_library(q4t_server STATIC src/server/chat_server.cpp
  src/server/embedding_assets.cpp
  src/server/model_assets.cpp
  src/server/asr_assets.cpp
  src/server/tts_assets.cpp
  src/server/tts_service.cpp
  src/server/tts_upload.cpp
  src/server/aligner_assets.cpp
  src/server/speaker_assets.cpp
  src/server/speaker_service.cpp
  src/server/diarized_output.cpp
  src/server/speaker_reference.cpp
  src/server/chat_speaker_backend.cpp
  src/server/chat_speaker_execution.cpp
  src/server/chat_speaker_turns.cpp
  src/server/separator_assets.cpp
  src/server/separator_service.cpp
  src/server/chat_separator_backend.cpp
  src/server/chat_separator_execution.cpp
  src/server/overlapping_output.cpp
  src/server/vad_assets.cpp
  src/server/asr_service.cpp
  src/server/aligner_service.cpp
  src/server/asr_request.cpp
  src/server/speech_request.cpp
  src/server/voice_request.cpp
  src/server/voice_language.cpp
  src/server/voice_verification.cpp
  src/server/voice_api.cpp
  src/server/voice_registry.cpp
  src/server/chat_audio_output.cpp
  src/server/chat_audio_history.cpp
  src/server/chat_audio_synthesis.cpp
  src/server/chat_audio_inputs.cpp
  src/server/audio_transcript.cpp
  src/server/chat_audio_execution.cpp
  src/server/asr_response.cpp
  src/server/asr_stream_state.cpp
  src/server/asr_stream_output.cpp
  src/server/asr_stream_input.cpp
  src/server/realtime_asr_policy.cpp
  src/server/realtime_transcript_history.cpp
  src/server/realtime_conversation.cpp
  src/server/native_chat_generation.cpp
  src/server/realtime_response_output.cpp
  src/server/realtime_conversation_session.cpp
  src/server/realtime_trace.cpp
  src/server/realtime_trace_events.cpp
  src/server/realtime_trace_store.cpp
  src/server/realtime_trace_session.cpp
  src/server/realtime_trace_api.cpp
  src/server/realtime_wire_shape.cpp
  src/server/realtime_translation.cpp
  src/server/realtime_translation_session.cpp
  src/server/asr_statistics.cpp
  src/server/asr_alignment_output.cpp
  src/server/asr_chunk_output.cpp
  src/server/chat_asr_alignment.cpp
  src/server/chat_audio_translation.cpp
  src/server/chat_asr.cpp
  src/server/chat_realtime.cpp
  src/server/chat_realtime_secrets.cpp
  src/server/chat_realtime_translation.cpp
  src/server/chat_realtime_conversation.cpp
  src/server/chat_live.cpp
  src/server/chat_responses_websocket.cpp
  src/server/chat_live_media.cpp
  src/server/chat_live_sideband.cpp
  src/server/chat_realtime_stream.cpp
  src/server/chat_asr_execution.cpp
  src/server/chat_asr_backend.cpp
  src/server/chat_aligner_backend.cpp
  src/server/chat_vad_backend.cpp
  src/server/chat_aligner_execution.cpp
  src/server/object_store.cpp
  src/server/object_worker.cpp
  src/server/object_retention.cpp
  src/server/multipart.cpp
  src/server/binary_store.cpp
  src/server/input_snapshot.cpp
  src/server/application_payload.cpp
  src/server/input_snapshot_bindings.cpp
  src/server/files.cpp
  src/server/files_http.cpp
  src/server/uploads.cpp
  src/server/batch_input.cpp
  src/server/batch_state.cpp
  src/server/batch_checkpoint.cpp
  src/server/batch_budget.cpp
  src/server/batch_quota.cpp
  src/server/batch_results.cpp
  src/server/batch_finalization.cpp
  src/server/batch_usage.cpp
  src/server/batch_response_link.cpp
  src/server/batch_preparation.cpp
  src/server/batch_execution.cpp
  src/server/batch_validation.cpp
  src/server/batch_jobs.cpp
  src/server/application_owner.cpp
  src/server/batch_api.cpp
  src/server/file_input.cpp
  src/server/file_image.cpp
  src/server/file_webp.cpp
  src/server/file_video.cpp
  src/server/file_audio.cpp
  src/server/file_audio_worker.cpp
  src/server/speech_encode.cpp
  src/server/speech_encode_worker.cpp
  src/server/speech_flac.cpp
  src/server/speech_codec_stream.cpp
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
  src/server/speech_codec_stream_worker.cpp
  src/server/file_video_worker.cpp
  src/server/file_video_sandbox.cpp
  src/server/file_webp_worker.cpp
  src/server/file_fetch.cpp
  src/server/web_search_contract.cpp
  src/server/web_search_fetch.cpp
  src/server/web_search_rank.cpp
  src/server/web_page_html.cpp
  src/server/web_page_worker.cpp
  src/server/web_page_record.cpp
  src/server/web_index.cpp
  src/server/web_policy.cpp
  src/server/web_provider.cpp
  src/server/web_execution.cpp
  src/server/file_fetch_policy.cpp
  src/server/file_fetch_http.cpp
  src/server/sip_webhook.cpp
  src/server/webhook_transport.cpp
  src/server/eval_report.cpp
  src/server/eval_runs.cpp
  src/server/eval_dispatcher.cpp
  src/server/eval_sampling.cpp
  src/server/eval_tool_credentials.cpp
  src/server/eval_trajectory.cpp
  src/server/eval_stored_inputs.cpp
  src/server/eval_similarity.cpp
  src/server/eval_execution.cpp
  src/server/eval_model_grading.cpp
  src/server/eval_grading.cpp
  src/server/evals.cpp
  src/server/chatkit_sessions.cpp
  src/server/chatkit_client.cpp
  src/server/chatkit_attachments.cpp
  src/server/chatkit_transcription.cpp
  src/server/chatkit_thread_state.cpp
  src/server/chatkit_workflow.cpp
  src/server/chatkit_actions.cpp
  src/server/chatkit_widget_stream.cpp
  src/server/chatkit_structured.cpp
  src/server/chatkit_retry.cpp
  src/server/chatkit_threads.cpp
  src/server/chatkit_credentials.cpp
  src/server/safety_records.cpp
  src/server/video_characters.cpp
  src/server/safety_cli.cpp
  src/server/webhook_registry.cpp
  src/server/webhook_keys.cpp
  src/server/webhook_events.cpp
  src/server/webhook_dispatcher.cpp
  src/server/sip_service.cpp
  src/server/sip_child.cpp
  src/server/mcp_http.cpp
  src/server/mcp_policy.cpp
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
  src/server/mcp_tunnel.cpp
  src/server/mcp_tunnel_api.cpp
  src/server/mcp_tunnel_transport.cpp
  src/server/mcp_tunnel_agent_http.cpp
  src/server/mcp_tunnel_agent.cpp
  src/server/mcp_tunnel_agent_config.cpp
  src/server/mcp_content.cpp
  src/server/mcp_projection.cpp
  src/server/mcp_transport.cpp
  src/server/responses_mcp.cpp
  src/server/responses_mcp_state.cpp
  src/server/responses_mcp_output.cpp
  src/server/responses_mcp_binding.cpp
  src/server/responses_mcp_preparation.cpp
  src/server/responses_mcp_media.cpp
  src/server/responses_execution_mcp_media.cpp
  src/server/responses_mcp_execution.cpp
  src/server/file_document.cpp
  src/server/file_document_worker.cpp
  src/server/skill_manifest.cpp
  src/server/skill_yaml.cpp
  src/server/skill_bundle.cpp
  src/server/skill_worker.cpp
  src/server/skills.cpp
  src/server/skill_upload.cpp
  src/server/file_document_sandbox.cpp
  src/server/file_package.cpp
  src/io/zip_bzip2.cpp
  src/io/zip_lzma.cpp
  src/io/zip_ppmd.cpp
  src/io/zip_zstd.cpp
  src/server/file_zip.cpp
  src/server/markup_text.cpp
  src/server/file_office.cpp
  src/server/file_office_common.cpp
  src/server/file_office_xml.cpp
  src/server/file_office_text.cpp
  src/server/file_office_sheet.cpp
  src/server/file_office_odf.cpp
  src/server/file_rtf.cpp
  src/server/file_rtf_encoding.cpp
  src/server/file_legacy.cpp
  src/server/file_legacy_worker.cpp
  src/server/file_legacy_workspace.cpp
  src/server/file_legacy_sandbox.cpp
  src/server/file_extract.cpp
  src/server/file_snapshot.cpp
  src/server/file_expansion.cpp
  src/server/file_input_policy.cpp
  src/server/chat_file_inputs.cpp
  src/server/chat_web_search.cpp
  src/server/model_preparation.cpp
  src/server/file_source.cpp
  src/server/file_pdf.cpp
  src/server/file_pdf_worker.cpp
  src/server/file_pdf_sandbox.cpp
  src/server/responses_state.cpp
  src/server/responses_execution.cpp
  src/server/responses_execution_files.cpp
  src/server/responses_execution_inputs.cpp
  src/server/responses_execution_compaction.cpp
  src/server/responses_jobs.cpp
  src/server/responses_owner.cpp
  src/server/progress_transport.cpp
  src/server/responses_api.cpp
  src/server/application_query.cpp
  src/server/conversation_state.cpp
  src/server/stored_write.cpp
  src/server/conversation_api.cpp
  src/server/prompt_template.cpp
  src/server/prompt_cache_policy.cpp
  src/server/prompt_cache_diagnostics.cpp
  src/server/prompt_registry.cpp
  src/server/prompt_api.cpp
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
  src/server/agent_automation_dispatcher.cpp
  src/server/agent_automation_delivery.cpp
  src/server/agent_automation_queue.cpp
  src/server/agent_automation_list.cpp
  src/server/agent_automation_registry.cpp
  src/server/agent_definition_cipher.cpp
  src/server/agent_automation_target.cpp
  src/server/agent_session_turn.cpp
  src/server/agent_subagent.cpp
  src/server/agent_session_traces.cpp
  src/server/agent_environment_template.cpp
  src/server/agent_environment_definition.cpp
  src/server/agent_environment_config.cpp
  src/server/agent_environment.cpp
  src/server/agent_environment_preparer.cpp
  src/server/agent_environment_files.cpp
  src/server/agent_environment_workspace.cpp
  src/server/agent_workspace_copy.cpp
  src/server/agent_artifact_capture.cpp
  src/server/agent_artifact_http.cpp
  src/server/agent_session_mcp.cpp
  src/server/agent_session_http.cpp
  src/server/agent_session_cancel.cpp
  src/server/agent_session_settings.cpp
  src/server/agent_session_events.cpp
  src/server/chat_storage.cpp
  src/server/chat_storage_options.cpp
  src/server/responses_item_shape.cpp
  src/server/model_catalog.cpp
  src/server/client_policy.cpp
  src/server/client_policy_admin.cpp
  src/server/client_rate_state.cpp
  src/server/client_request.cpp
  src/server/chat_device_memory.cpp
  src/server/chat_health.cpp
  src/server/memory_admission.cpp
  src/server/chat_memory.cpp
  src/server/chat_capabilities.cpp
  src/server/server_options.cpp
  src/server/object_store_options.cpp
  src/server/chat_http.cpp
  src/server/http_response.cpp
  src/server/finite_response.cpp
  src/server/native_responses_stream.cpp
  src/server/responses_websocket.cpp
  src/server/responses_websocket_session.cpp
  src/server/responses_websocket_steering.cpp
  src/server/chat_response_parser.cpp
  src/server/thinking_budget.cpp
  src/server/text_stop.cpp
  src/server/reasoning_options.cpp
  src/server/output_schema.cpp
  src/server/schema_decimal.cpp
  src/server/schema_graph.cpp
  src/server/schema_prefix.cpp
  src/server/schema_receipt.cpp
  src/server/schema_token_guard.cpp
  src/server/schema_number_grammar.cpp
  src/server/schema_grammar.cpp
  src/server/schema_string.cpp
  src/server/schema_string_grammar.cpp
  src/server/schema_idna.cpp
  src/server/output_constraints.cpp
  src/server/grammar_process.cpp
  src/server/worker_io_broker.cpp
  src/server/grammar_worker.cpp
  src/server/structured_decoder.cpp
  src/server/chat_input.cpp
  src/server/media_admission.cpp
  src/server/media_cache.cpp
  src/server/chat_prompt.cpp
  src/server/chat_plan.cpp
  src/server/chat_preflight.cpp
  src/server/chat_input_tokens.cpp
  src/server/chat_metrics.cpp
  src/server/chat_admission.cpp
  src/server/chat_scheduler.cpp
  src/server/chat_generation.cpp
  src/server/chat_responses.cpp
  src/server/chat_moderations.cpp
  src/server/chat_decisions.cpp
  src/server/chat_embeddings.cpp
  src/server/chat_embedding_backend.cpp
  src/server/chat_vector_ingestion.cpp
  src/server/chat_vector_search.cpp
  src/server/chat_model_step.cpp
  src/server/session_cache.cpp
  src/server/cache_io.cpp
  src/server/cache_worker.cpp
  src/server/session_state.cpp
  src/server/http_request.cpp
  src/server/websocket.cpp
  src/server/realtime_duplex_input.cpp
  src/server/realtime_conversation_input.cpp
  src/server/realtime_legacy_credentials.cpp
  src/server/realtime_legacy_events.cpp
  src/server/realtime_transcription_protocol.cpp
  src/server/realtime_transcription_pump.cpp
  src/server/realtime_session_pump.cpp
  src/server/realtime_conversation_pump.cpp
  src/server/realtime_chat_plan.cpp
  src/server/live_configuration.cpp
  src/server/live_media_policy.cpp
  src/server/live_media_call.cpp
  src/server/realtime_media_call.cpp
  src/server/translation_media_call.cpp
  src/server/realtime_client_ticket.cpp
  src/server/managed_chatkit_key.cpp
  src/server/realtime_client_secrets.cpp
  src/server/realtime_webrtc_request.cpp
  src/server/realtime_call_pcm.cpp
  src/server/live_sideband.cpp
  src/server/live_media_process.cpp
  src/server/sip_outbound_request.cpp
  src/server/sip_outbound_call.cpp
  src/server/live_responses_settings.cpp
  src/server/live_responses_validation.cpp
  src/server/live_responses_turn.cpp
  src/server/live_responses_execution.cpp
  src/server/live_responses_delegate.cpp
  src/server/live_decision_items.cpp
  src/server/live_decision_execution.cpp
  src/server/live_decision_delegate.cpp
  src/server/live_recording.cpp
  src/server/live_recording_store.cpp
  src/server/decision_plan.cpp
  src/server/decision_scoring.cpp
  src/server/live_session.cpp
  src/server/live_session_pump.cpp
  src/server/live_audio_input.cpp
  src/server/live_audio_output.cpp
  src/server/live_audio_fixture.cpp
  src/server/live_frontend_work.cpp
  src/server/live_frontend.cpp
  src/server/live_client_context.cpp
  src/server/live_native_backend.cpp
  src/server/realtime_mcp_definitions.cpp
  src/server/realtime_mcp_catalog.cpp
  src/server/realtime_mcp_imports.cpp
  src/server/realtime_mcp_item.cpp
  src/server/realtime_mcp_execution.cpp
  src/server/realtime_mcp_calls.cpp
  src/server/realtime_mcp_context.cpp
  src/server/realtime_mcp_history.cpp
  src/server/realtime_prompt_settings.cpp
  src/server/realtime_file_inputs.cpp
  src/server/realtime_chat_execution.cpp
  src/server/realtime_noise_input.cpp
  src/server/realtime_transcription_session.cpp
  src/server/realtime_semantic_vad.cpp
  src/server/realtime_semantic_turn.cpp
  src/server/realtime_semantic_score.cpp
  src/server/realtime_semantic_session.cpp
  src/server/realtime_vad.cpp
  src/server/realtime_audio_export.cpp
  src/server/realtime_speech_encoder.cpp
  src/server/realtime_speech_history.cpp
  src/server/realtime_speech_execution.cpp
  src/server/realtime_audio_history.cpp
  src/server/realtime_pcm.cpp
  src/server/realtime_audio_queue.cpp
  src/server/websocket_session.cpp
  src/server/input_contract.cpp
  src/server/chat_contract.cpp
  src/server/sampling.cpp
  src/server/prediction.cpp
  src/server/custom_tools.cpp
  src/server/custom_grammar.cpp
  src/server/custom_regex.cpp
  src/server/legacy_tools.cpp
  src/server/token_logprobs.cpp
    src/server/completion_plan.cpp
    src/server/completion_response.cpp
    src/server/responses_output.cpp
    src/server/responses_input.cpp
    src/server/responses_computer.cpp
    src/server/tool_result_schema.cpp
    src/server/tool_result_contracts.cpp
    src/server/responses_plan.cpp
    src/server/responses_tokens.cpp
    src/server/responses_summary.cpp
    src/server/responses_reasoning.cpp
    src/server/access_program.cpp
    src/server/moderation.cpp
    src/server/moderations_plan.cpp
    src/server/moderations_execution.cpp
    src/server/embeddings_plan.cpp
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
    src/server/responses_tool_search.cpp
    src/server/responses_tool_catalog_history.cpp
    src/server/responses_tool_search_output.cpp
    src/server/responses_tool_search_execution.cpp
    src/server/responses_file_search_output.cpp
    src/server/responses_file_search_execution.cpp
    src/server/responses_file_search_view.cpp
    src/server/responses_file_citations.cpp
    src/server/vector_search_api.cpp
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
    src/server/embeddings_execution.cpp
    src/server/embedding_metadata.cpp
    src/server/responses_execution_moderation.cpp
  src/server/chat_choices.cpp
  src/server/chat_moderation.cpp
  src/server/chat_tool_history.cpp
                             src/server/chat_template.cpp)
target_include_directories(q4t_server PUBLIC include)
target_include_directories(q4t_server PRIVATE ${Q4T_CHAT_PROTOCOL_INCLUDE_DIR})
q4t_link_structured_output(q4t_server)
include(cmake/NativeCrypto.cmake)
include(cmake/NativeDocuments.cmake)
target_sources(q4t_server PRIVATE src/server/native_crypto.cpp
  src/server/state_cipher.cpp src/server/responses_crypto.cpp
  src/server/responses_compaction.cpp
  src/server/state_key_admin.cpp src/server/state_key_cli.cpp
  src/server/state_retention_cli.cpp)
q4t_link_fetch_tls(q4t_server)
q4t_link_native_documents(q4t_server)
include(cmake/NativeProgrammatic.cmake)
target_sources(q4t_server PRIVATE src/server/native_python.cpp
  src/server/eval_meteor.cpp src/server/meteor_porter.cpp
  src/server/meteor_wordnet.cpp
  ${Q4T_HOSTED_SHELL_SOURCES}
  src/server/program_worker.cpp
  src/server/responses_program.cpp
  src/server/responses_program_plan.cpp
  src/server/responses_program_output.cpp
  src/server/responses_program_execution.cpp
  src/server/program_vm.cpp)
q4t_link_native_programmatic(q4t_server)
option(Q4T_SERVE_FAULT_INJECTION "Validation-only serving fault hooks" OFF)
if(Q4T_SERVE_FAULT_INJECTION)
  target_compile_definitions(q4t_server PRIVATE Q4T_SERVE_FAULT_INJECTION=1)
endif()
target_link_libraries(q4t_server PUBLIC q4t_model q4t_text q4t_io q4t_runtime
                                        q4t_alignment_words
                                        CUDA::cudart q4t_guardian_process)

# ---------------------------------------------------------------------------
# q4t — CLI executable
# ---------------------------------------------------------------------------
include(cmake/ServiceCLI.cmake)
add_executable(q4t src/main.cpp src/service/live_worker_exec.cpp
  src/server/serve_diagnostics.cpp)
q4t_link_structured_output(q4t)
if(NOT Q4T_ENABLE_LEGACY_SERVICE)
  q4t_check_native_links(q4t engine)
  include(cmake/NativeEngineKit.cmake)
  set(entry_dir "${CMAKE_CURRENT_BINARY_DIR}/entry-pin/$<CONFIG>")
  set(entry_pin "${entry_dir}/native_resource_pin.h")
  set(entry_script "${CMAKE_CURRENT_SOURCE_DIR}/cmake/NativeResourcePin.cmake")
  add_custom_command(OUTPUT "${entry_pin}"
    COMMAND "${CMAKE_COMMAND}" -E make_directory "${entry_dir}"
    COMMAND "${CMAKE_COMMAND}" "-DENGINE=$<TARGET_FILE:q4t>"
      "-DOUTPUT=${entry_pin}" -P "${entry_script}"
    DEPENDS q4t "${entry_script}" VERBATIM)
  add_executable(q4t_resource_enter src/service/native_resource_entry.cpp
    "${entry_pin}")
  target_link_libraries(q4t_resource_enter PRIVATE q4t_resource_admin)
  target_include_directories(q4t_resource_enter PRIVATE "${entry_dir}")
  set_target_properties(q4t_resource_enter PROPERTIES OUTPUT_NAME q4t-resource-enter)
  q4t_check_native_links(q4t_resource_enter entry)
  add_custom_target(q4t_strict_direct_links
    COMMAND "${CMAKE_COMMAND}" "-DBINARY=$<TARGET_FILE:q4t_resource_enter>"
      "-DREADELF=${CMAKE_READELF}" -DPROFILE=entry
      -P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/NativeLinkAudit.cmake"
    COMMAND "${CMAKE_COMMAND}" "-DBINARY=$<TARGET_FILE:q4t_resource_control>"
      "-DREADELF=${CMAKE_READELF}" -DPROFILE=resource
      -P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/NativeLinkAudit.cmake"
    COMMAND "${CMAKE_COMMAND}" "-DBINARY=$<TARGET_FILE:q4t_guardian>"
      "-DREADELF=${CMAKE_READELF}" -DPROFILE=guardian
      -P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/NativeLinkAudit.cmake"
    COMMAND "${CMAKE_COMMAND}" "-DBINARY=$<TARGET_FILE:q4t_ingress>"
      "-DREADELF=${CMAKE_READELF}" -DPROFILE=ingress
      -P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/NativeLinkAudit.cmake"
    COMMAND "${CMAKE_COMMAND}" "-DBINARY=$<TARGET_FILE:q4t>"
      "-DREADELF=${CMAKE_READELF}" -DPROFILE=engine
      -P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/NativeLinkAudit.cmake"
    DEPENDS q4t q4t_guardian q4t_ingress q4t_resource_control
            q4t_resource_enter VERBATIM)
endif()
target_include_directories(q4t PRIVATE include)
target_link_libraries(q4t PRIVATE q4t_model q4t_text q4t_ple q4t_quant
                                  q4t_server q4t_service_cli CUDA::cudart)

add_library(q4t_startup_plan STATIC
  src/runtime/startup_plan.cpp
  src/runtime/startup_model_plan.cpp
  src/runtime/startup_mtp_plan.cpp)
target_include_directories(q4t_startup_plan PUBLIC include)
target_link_libraries(q4t_startup_plan PUBLIC q4t_model q4t_runtime)
target_link_libraries(q4t_server PUBLIC q4t_startup_plan)

# Host metadata verification only. No CUDA allocation or weight payload reads.
add_executable(q4t_text_plan EXCLUDE_FROM_ALL tools/verify/text_plan.cpp)
target_link_libraries(q4t_text_plan PRIVATE q4t_startup_plan q4t_text)
add_executable(q4t_text_capture EXCLUDE_FROM_ALL tools/verify/text_capture.cpp)
target_link_libraries(q4t_text_capture PRIVATE q4t_startup_plan q4t_text)
add_executable(q4t_qsa_35b_exact EXCLUDE_FROM_ALL tools/verify/qsa_35b_exact.cu)
target_link_libraries(q4t_qsa_35b_exact PRIVATE q4t_model)

if(Q4T_STARTUP_RESOURCE_PLAN)
  target_compile_definitions(q4t_server PRIVATE Q4T_STARTUP_RESOURCE_PLAN=1)
  target_sources(q4t PRIVATE tools/verify/startup_plan/reservation.cpp)
  target_link_libraries(q4t PRIVATE ${CMAKE_DL_LIBS})
  foreach(api cudaMalloc cudaFree cudaHostAlloc cudaMallocHost cudaFreeHost
              cudaMallocAsync cudaFreeAsync cudaStreamSynchronize
              cudaDeviceSynchronize cudaEventRecord cudaEventSynchronize)
    target_link_options(q4t PRIVATE "LINKER:--wrap=${api}")
  endforeach()
else()
  # PUBLIC keeps ChatServer's member layout identical in all translation units.
  target_compile_definitions(q4t_server PUBLIC Q4T_STARTUP_RESERVATION=1)
  target_sources(q4t PRIVATE src/runtime/startup_reservation.cpp
                            src/runtime/cuda_allocation_quota.cpp)
  # No per-operation tracing. Unknown cleanup/completion fails closed even
  # with --startup-plan off; existing handled serve releases retain errors.
  include(cmake/CudaCleanupBoundary.cmake)
  q4t_link_cuda_cleanup(q4t)

  add_executable(q4t_cleanup_probe EXCLUDE_FROM_ALL
    tools/serve_backend_cleanup/cleanup_probe.cpp
    src/runtime/startup_reservation.cpp src/runtime/cuda_allocation_quota.cpp)
  target_include_directories(q4t_cleanup_probe PRIVATE include)
  target_link_libraries(q4t_cleanup_probe PRIVATE q4t_startup_plan CUDA::cudart)
  q4t_link_cuda_cleanup(q4t_cleanup_probe)
endif()

# ---------------------------------------------------------------------------
# q4t_bench_full_attn — full-attention (QSA) block benchmark (prefill tuning)
# ---------------------------------------------------------------------------
add_executable(q4t_bench_full_attn tools/bench_full_attn.cu)
target_include_directories(q4t_bench_full_attn PRIVATE include)
target_link_libraries(q4t_bench_full_attn PRIVATE q4t_model q4t_io
                                                  CUDA::cudart)

# q4t_sparse_gather_microbench — scatter-vs-ordered 1KB gather bandwidth
# probe (isolates the DRAM-locality lever for SparseAttentionKernel)
add_executable(q4t_sparse_gather_microbench tools/sparse_gather_microbench.cu)
target_link_libraries(q4t_sparse_gather_microbench PRIVATE CUDA::cudart)

# q4t_chunk_prefill_diag — one-shot vs chunked prefill logits comparison
# (262K chunked-prefill correctness diagnostic)
add_executable(q4t_chunk_prefill_diag tools/chunk_prefill_diag.cu)
target_include_directories(q4t_chunk_prefill_diag PRIVATE include)
target_link_libraries(q4t_chunk_prefill_diag PRIVATE q4t_model q4t_io
                                                     CUDA::cudart)

# q4t_fp8_gemv_proto — W8A16 FP8 GEMV feasibility spike (decode projection
# lever; standalone, synthetic weights, no model load)
add_executable(q4t_fp8_gemv_proto tools/fp8_gemv_proto.cu)
target_link_libraries(q4t_fp8_gemv_proto PRIVATE CUDA::cudart)

# q4t_small_m_gemm_bench — hand-written W8A16 small-M GEMM vs cuBLASLt BF16
# (extends FP8 to batched decode M=2..16; measures the crossover).
add_executable(q4t_small_m_gemm_bench tools/small_m_gemm_bench.cu)
target_link_libraries(q4t_small_m_gemm_bench PRIVATE CUDA::cudart CUDA::cublasLt)

# q4t_small_m_gemm_v2_bench — SM110a-tuned hand-written BF16 small-M GEMM
# (smem-staged x, f32x2 FMA, MAXM templated) vs cuBLASLt on the model's real
# dense projection shapes; L2-defeated weight pool (DRAM regime).
add_executable(q4t_small_m_gemm_v2_bench tools/small_m_gemm_v2_bench.cu)
target_link_libraries(q4t_small_m_gemm_v2_bench PRIVATE CUDA::cudart CUDA::cublasLt)

# q4t_small_m_gemm_v3_bench — contiguous-vs-scattered column mapping variants
# (bit-identical to production scattered) on the real verify (T=4) shapes.
add_executable(q4t_small_m_gemm_v3_bench tools/small_m_gemm_v3_bench.cu)
target_link_libraries(q4t_small_m_gemm_v3_bench PRIVATE CUDA::cudart CUDA::cublasLt)

# q4t_hc_inject_bench — HC inject GEMV variants (T=4 multi-row / T=1 decode),
# L2-defeated per-call timing.
add_executable(q4t_hc_inject_bench tools/hc_inject_bench.cu)
target_link_libraries(q4t_hc_inject_bench PRIVATE CUDA::cudart)

# q4t_moe_grouped_bench — grouped FP4 MoE GEMM benefit probe (per-expert
# cuBLASLt vs weight-streaming floor; no model load)
add_executable(q4t_moe_grouped_bench tools/moe_grouped_bench.cu)
target_include_directories(q4t_moe_grouped_bench PRIVATE include)
target_link_libraries(q4t_moe_grouped_bench PRIVATE q4t_quant CUDA::cudart)

# q4t_gemm_roofline_bench — cuBLASLt BF16 TFLOPS on the model's real dense
# GEMM shapes across T (Pole 2 compute-roof ruler; no model load).
add_executable(q4t_gemm_roofline_bench tools/gemm_roofline_bench.cu)
target_link_libraries(q4t_gemm_roofline_bench PRIVATE CUDA::cudart
                                                     CUDA::cublasLt)

# CPU-only request planner probe; linking the runner does not execute CUDA.
add_executable(q4t_preflight_probe EXCLUDE_FROM_ALL
  tools/serve_preflight/prompt_probe.cpp)
target_link_libraries(q4t_preflight_probe PRIVATE q4t_server)
target_compile_options(q4t_preflight_probe PRIVATE -Wall -Wextra -Werror)
q4t_link_structured_output(q4t_preflight_probe)

# CPU-only request shape/semantic probe, using the current server identity.
add_executable(q4t_contract_probe EXCLUDE_FROM_ALL
  tools/serve_protocol/contract_probe.cpp)
target_link_libraries(q4t_contract_probe PRIVATE q4t_server)
target_compile_options(q4t_contract_probe PRIVATE -Wall -Wextra -Werror)
q4t_link_structured_output(q4t_contract_probe)

# Actual preparation/HTTP handlers; no model load. Run under gpu_exclusive.
add_executable(q4t_prepare_lock_probe EXCLUDE_FROM_ALL
  tools/serve_prepare_lock/probe.cpp)
target_link_libraries(q4t_prepare_lock_probe PRIVATE q4t_server)
target_compile_options(q4t_prepare_lock_probe PRIVATE -Wall -Wextra -Werror)
q4t_link_structured_output(q4t_prepare_lock_probe)
if(NOT Q4T_STARTUP_RESOURCE_PLAN)
  target_sources(q4t_prepare_lock_probe PRIVATE
    src/runtime/startup_reservation.cpp src/runtime/cuda_allocation_quota.cpp)
  q4t_link_cuda_cleanup(q4t_prepare_lock_probe)
endif()

# Real accept loop, unloaded model. Run as a non-root user under gpu_exclusive.
add_executable(q4t_http_pressure_probe EXCLUDE_FROM_ALL
  tools/serve_reliability/http_pressure_probe.cpp)
target_link_libraries(q4t_http_pressure_probe PRIVATE q4t_server)
target_compile_options(q4t_http_pressure_probe PRIVATE -Wall -Wextra -Werror)
target_link_options(q4t_http_pressure_probe PRIVATE
  "LINKER:--wrap=accept4" "LINKER:--wrap=poll")
q4t_link_structured_output(q4t_http_pressure_probe)
if(NOT Q4T_STARTUP_RESOURCE_PLAN)
  target_sources(q4t_http_pressure_probe PRIVATE
    src/runtime/startup_reservation.cpp src/runtime/cuda_allocation_quota.cpp)
  q4t_link_cuda_cleanup(q4t_http_pressure_probe)
endif()

# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
if(Q4T_BUILD_TESTS)
  enable_testing()
  set(Q4T_TEST_SOURCES
    tests/ple_ngram_hash_test.cpp
    tests/ple_page_reader_test.cpp
    tests/ple_fp8_convert_test.cpp
    tests/ple_e2e_gather_test.cpp
    tests/ple_working_memory_test.cpp
    tests/io_json_test.cpp
    tests/runtime_memory_budget_test.cpp
    tests/server_memory_admission_test.cpp
    src/server/memory_admission.cpp
    tests/model_sequence_test.cpp
    tests/server_http_request_test.cpp
    tests/server_http_upgrade_test.cpp
    tests/server_websocket_test.cpp
    tests/server_responses_websocket_test.cpp
    tests/server_realtime_duplex_input_test.cpp
    tests/server_realtime_conversation_input_test.cpp
    tests/server_realtime_audio_export_test.cpp
    tests/server_realtime_speech_encoder_test.cpp
    tests/server_realtime_speech_history_test.cpp
    tests/server_realtime_speech_execution_test.cpp
    tests/server_realtime_speech_output_test.cpp
    tests/server_realtime_audio_history_test.cpp
    tests/server_realtime_pcm_test.cpp
    tests/noise_reduction_test.cpp
    tests/server_realtime_vad_test.cpp
    tests/server_realtime_noise_test.cpp
    tests/server_realtime_pump_test.cpp
    tests/server_object_diagnostics_test.cpp
    tests/server_vector_ingestion_diagnostics_test.cpp
    tests/server_asr_stream_state_test.cpp
    tests/server_asr_stream_output_test.cpp
    tests/server_asr_stream_input_test.cpp
    tests/server_realtime_transcript_history_test.cpp
    tests/server_realtime_conversation_test.cpp
    tests/server_realtime_shape_test.cpp
    tests/server_realtime_translation_test.cpp
    tests/server_realtime_response_output_test.cpp
    tests/server_realtime_conversation_session_test.cpp
    tests/server_realtime_conversation_pump_test.cpp
    tests/server_realtime_chat_plan_test.cpp
    tests/server_realtime_mcp_definitions_test.cpp
    tests/server_realtime_mcp_catalog_test.cpp
    tests/server_realtime_mcp_imports_test.cpp
    tests/server_realtime_mcp_output_test.cpp
    tests/server_realtime_mcp_item_test.cpp
    tests/server_realtime_mcp_calls_test.cpp
    tests/server_realtime_mcp_context_test.cpp
    tests/server_realtime_prompt_settings_test.cpp
    tests/server_realtime_file_inputs_test.cpp
    tests/server_realtime_chat_execution_test.cpp
    tests/server_realtime_transcription_test.cpp
    tests/server_realtime_semantic_vad_test.cpp
    tests/server_realtime_semantic_turn_test.cpp
    tests/server_realtime_audio_queue_test.cpp
    tests/server_websocket_session_test.cpp
    tests/server_http_framing_test.cpp
    tests/server_http_session_test.cpp
    tests/server_http_observation_test.cpp
    tests/server_chat_contract_test.cpp
    src/server/chat_capabilities.cpp
    tests/server_chat_capabilities_test.cpp
    src/server/chat_tool_history.cpp
    src/server/chat_template.cpp
    tests/server_chat_tool_history_test.cpp
    src/server/chat_response_parser.cpp
    src/server/thinking_budget.cpp
    src/server/text_stop.cpp
    src/server/reasoning_options.cpp
    tests/server_chat_response_parser_test.cpp
    tests/server_thinking_budget_test.cpp
    tests/server_text_stop_test.cpp
    src/server/output_schema.cpp
    src/server/schema_decimal.cpp
    src/server/schema_graph.cpp
    src/server/schema_prefix.cpp
    src/server/schema_receipt.cpp
    src/server/schema_token_guard.cpp
    src/server/schema_number_grammar.cpp
    src/server/schema_grammar.cpp
    src/server/schema_string.cpp
    src/server/schema_string_grammar.cpp
    src/server/schema_idna.cpp
    tests/server_schema_graph_test.cpp
    tests/server_schema_prefix_test.cpp
    tests/server_schema_string_test.cpp
    src/server/output_constraints.cpp
    src/server/grammar_process.cpp
    src/server/grammar_worker.cpp
    src/server/structured_decoder.cpp
    tests/server_output_constraints_test.cpp
    src/server/input_contract.cpp
    src/server/chat_contract.cpp
    src/server/chat_storage_options.cpp
    src/server/sampling.cpp
    src/server/prediction.cpp
    src/server/custom_tools.cpp
    src/server/custom_grammar.cpp
    src/server/custom_regex.cpp
    src/server/legacy_tools.cpp
    src/server/token_logprobs.cpp
    src/server/completion_plan.cpp
    src/server/completion_response.cpp
    src/server/responses_output.cpp
    src/server/responses_input.cpp
    src/server/responses_computer.cpp
    src/server/tool_result_schema.cpp
    src/server/tool_result_contracts.cpp
    src/server/responses_plan.cpp
    src/server/responses_tokens.cpp
    src/server/responses_summary.cpp
    src/server/responses_reasoning.cpp
    src/server/access_program.cpp
    src/server/moderation.cpp
    src/server/moderations_plan.cpp
    src/server/moderations_execution.cpp
    src/server/embeddings_plan.cpp
    src/server/vector_search_plan.cpp
    src/server/vector_search_rank.cpp
    src/server/vector_search_corpus.cpp
    src/server/vector_search_execution.cpp
    src/server/vector_query_rewrite.cpp
    src/server/responses_file_search.cpp
    src/server/responses_tool_search.cpp
    src/server/responses_tool_catalog_history.cpp
    src/server/responses_tool_search_output.cpp
    src/server/responses_tool_search_execution.cpp
    src/server/responses_file_search_output.cpp
    src/server/responses_file_search_execution.cpp
    src/server/responses_file_search_view.cpp
    src/server/responses_file_citations.cpp
    src/server/vector_search_api.cpp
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
    src/server/embeddings_execution.cpp
    src/server/embedding_metadata.cpp
    src/server/responses_execution_moderation.cpp
    src/server/chat_choices.cpp
  src/server/chat_moderation.cpp
    src/server/model_catalog.cpp
    tests/server_sampling_test.cpp
    tests/server_completion_test.cpp
    tests/server_responses_output_test.cpp
    tests/server_responses_agent_tree_test.cpp
    tests/server_responses_input_test.cpp
    tests/server_tool_result_test.cpp
    tests/server_responses_plan_test.cpp
    tests/server_responses_tokens_test.cpp
    tests/server_responses_reasoning_test.cpp
    tests/server_access_program_test.cpp
    tests/server_moderation_test.cpp
    tests/server_chat_moderation_test.cpp
    tests/server_moderations_api_test.cpp
    tests/server_embeddings_api_test.cpp
    tests/server_vector_search_test.cpp
    tests/server_responses_file_search_test.cpp
    tests/server_responses_tool_search_test.cpp
    tests/server_responses_tool_discovery_test.cpp
    tests/server_vector_search_execution_test.cpp
    tests/server_vector_index_test.cpp
    tests/server_vector_stores_test.cpp
    tests/server_vector_ingestion_test.cpp
    tests/server_vector_jobs_test.cpp
    tests/server_responses_context_test.cpp
    tests/server_prediction_test.cpp
    tests/server_legacy_tools_test.cpp
    tests/server_custom_tools_test.cpp
    tests/server_chat_sampling_response_test.cpp
    src/server/chat_prompt.cpp
    src/server/media_admission.cpp
    src/server/chat_plan.cpp
    tests/server_media_admission_test.cpp
    tests/server_chat_plan_test.cpp
    tests/server_sequence_admission_test.cpp
    src/server/server_options.cpp
    src/server/object_store_options.cpp
    src/server/http_response.cpp
  src/server/finite_response.cpp
  src/server/native_responses_stream.cpp
  src/server/responses_websocket.cpp
  src/server/responses_websocket_session.cpp
  src/server/responses_websocket_steering.cpp
    tests/server_http_response_test.cpp
    src/server/http_request.cpp
    src/server/websocket.cpp
    src/server/realtime_duplex_input.cpp
    src/server/realtime_conversation_input.cpp
    src/server/realtime_legacy_credentials.cpp
    src/server/realtime_legacy_events.cpp
    src/server/realtime_transcription_protocol.cpp
  src/server/realtime_transcription_pump.cpp
  src/server/realtime_session_pump.cpp
  src/server/realtime_conversation_pump.cpp
  src/server/realtime_chat_plan.cpp
  src/server/live_configuration.cpp
  src/server/live_media_policy.cpp
  src/server/live_media_call.cpp
  src/server/realtime_media_call.cpp
  src/server/translation_media_call.cpp
  src/server/realtime_client_ticket.cpp
  src/server/managed_chatkit_key.cpp
  src/server/realtime_client_secrets.cpp
  src/server/realtime_translation.cpp
  src/server/realtime_translation_session.cpp
  src/server/realtime_webrtc_request.cpp
  src/server/realtime_call_pcm.cpp
  src/server/live_sideband.cpp
  src/server/live_media_process.cpp
  src/server/sip_outbound_request.cpp
  src/server/sip_outbound_call.cpp
  src/server/live_responses_settings.cpp
  src/server/live_responses_validation.cpp
  src/server/live_responses_turn.cpp
  src/server/live_responses_execution.cpp
  src/server/live_responses_delegate.cpp
  src/server/live_decision_items.cpp
  src/server/live_decision_execution.cpp
  src/server/live_decision_delegate.cpp
  src/server/live_recording.cpp
  src/server/live_recording_store.cpp
  src/server/decision_plan.cpp
  src/server/decision_scoring.cpp
  src/server/live_session.cpp
  src/server/live_session_pump.cpp
  src/server/live_audio_input.cpp
  src/server/live_audio_output.cpp
  src/server/live_audio_fixture.cpp
  src/server/live_frontend_work.cpp
  src/server/live_frontend.cpp
  src/server/live_client_context.cpp
  src/server/live_native_backend.cpp
  src/server/realtime_mcp_definitions.cpp
  src/server/realtime_mcp_catalog.cpp
  src/server/realtime_mcp_imports.cpp
  src/server/realtime_mcp_item.cpp
  src/server/realtime_mcp_execution.cpp
  src/server/realtime_mcp_calls.cpp
  src/server/realtime_mcp_context.cpp
  src/server/realtime_mcp_history.cpp
  src/server/realtime_prompt_settings.cpp
  src/server/realtime_file_inputs.cpp
  src/server/realtime_chat_execution.cpp
  src/server/realtime_noise_input.cpp
  src/server/realtime_transcription_session.cpp
  src/server/realtime_semantic_vad.cpp
  src/server/realtime_semantic_turn.cpp
  src/server/realtime_semantic_score.cpp
  src/server/realtime_semantic_session.cpp
    src/server/realtime_vad.cpp
    src/server/realtime_audio_export.cpp
  src/server/realtime_speech_encoder.cpp
  src/server/realtime_speech_history.cpp
  src/server/realtime_speech_execution.cpp
  src/server/realtime_audio_history.cpp
  src/server/realtime_pcm.cpp
    src/server/realtime_audio_queue.cpp
    src/server/websocket_session.cpp
    tests/flash_checkpoint_test.cpp
    tests/io_safetensors_test.cpp
    tests/io_model_config_test.cpp
    tests/io_weight_loader_test.cpp
    tests/quant_fp4_test.cpp
    tests/quant_moe_load_test.cpp
    tests/quant_moe_gemm_test.cpp
    tests/quant_moe_residency_test.cpp
    tests/moe_decode_grouped_test.cpp
    tests/model_hyperconnection_test.cpp
    tests/model_linear_attention_test.cpp
    tests/model_full_attention_test.cpp
    tests/agent_attention_layout_test.cpp
    tests/streaming_topk_test.cpp
    tests/decode_topk_test.cpp
    tests/model_decoder_layer_test.cpp
    tests/model_ple_layer_test.cpp
    tests/model_head_test.cpp
    tests/gemv_fp8_test.cpp
    tests/gemm_t1_vs_tk1_test.cpp
    tests/model_forward_test.cpp
    tests/moe_replay_contract_test.cpp
    tests/model_moe_test.cpp
    tests/model_verify_multi_test.cpp
    tests/model_verify_ckpt_test.cpp
    tests/model_verify_ckpt_samepath_test.cpp
    tests/model_prefill_batch_test.cpp
    tests/model_mixed_batch_test.cpp
    tests/mtp_position_metadata_test.cpp
    tests/mtp_draft_test.cpp
    tests/mtp_speculative_test.cpp
    tests/mtp_spec_multi_test.cpp
    tests/mtp_spec_accept_states_test.cpp
    tests/mtp_suffix_test.cpp
    tests/mtp_writer_row0_test.cpp
    tests/mem_alloc_probe_test.cpp
    tests/model_decode_rope_test.cpp
    tests/mtp_checkpoint_layout_test.cpp
    tests/mtp_path_triangle_test.cpp
    tests/vision_forward_test.cpp
    tests/model_vision_inject_test.cpp
    tests/vision_processor_test.cpp
    tests/video_processor_test.cpp
    tests/vision_e2e_test.cpp
    tests/test_main.cpp)
  set(Q4T_TEST_LIBS q4t_ple q4t_io q4t_quant q4t_model q4t_runtime)
  if(TARGET q4t_text)
    list(APPEND Q4T_TEST_SOURCES tests/text_tokenizer_test.cpp
                                 tests/mtp_verify_numerics_test.cpp
                                 tests/mtp_sixcell_test.cpp)
    list(APPEND Q4T_TEST_LIBS q4t_text)
  endif()
  add_executable(q4t_agent_capacity EXCLUDE_FROM_ALL
    tools/mtp_suffix_agent/capacity_probe.cpp)
  target_include_directories(q4t_agent_capacity PRIVATE include)
  target_link_libraries(q4t_agent_capacity PRIVATE ${Q4T_TEST_LIBS})

  add_executable(q4t_tests ${Q4T_TEST_SOURCES})
  add_executable(q4t_text_contracts EXCLUDE_FROM_ALL
    tests/test_main.cpp tests/io_model_config_test.cpp
    tests/flash_checkpoint_test.cpp tests/ple_page_reader_test.cpp
    tests/server_chat_message_profile_test.cpp
    tests/server_thinking_budget_test.cpp tests/qwen4_text_test.cpp)
  target_link_libraries(q4t_text_contracts PRIVATE q4t_server)
  target_compile_options(q4t_text_contracts PRIVATE -Wall -Wextra -Werror)
  add_executable(q4t_vision_tower_contract EXCLUDE_FROM_ALL
    tools/vision_service/tower_probe.cpp)
  target_include_directories(q4t_vision_tower_contract PRIVATE include)
  target_link_libraries(q4t_vision_tower_contract PRIVATE ${Q4T_TEST_LIBS})
  target_compile_options(q4t_vision_tower_contract PRIVATE -Wall -Wextra -Werror)
  q4t_link_structured_output(q4t_tests)
  target_sources(q4t_tests PRIVATE src/server/native_crypto.cpp
    tests/server_native_crypto_test.cpp)
  q4t_link_fetch_tls(q4t_tests)
q4t_link_native_documents(q4t_tests)
  q4t_link_native_programmatic(q4t_tests)
  if(Q4T_ENABLE_XGRAMMAR)
    target_sources(q4t_tests PRIVATE tests/server_structured_decoder_test.cpp
      tests/server_schema_language_test.cpp tests/server_schema_grammar_test.cpp
      tests/server_schema_string_grammar_test.cpp)
    list(APPEND Q4T_TEST_SOURCES tests/server_schema_token_guard_test.cpp)
  endif()
  target_include_directories(q4t_tests PRIVATE include)
  target_include_directories(q4t_tests PRIVATE ${Q4T_CHAT_PROTOCOL_INCLUDE_DIR})
  # Serve contract tests also need the current application/state dependencies.
  # Resolve those from the production library instead of a stale partial list.
  target_link_libraries(q4t_tests PRIVATE q4t_server ${Q4T_TEST_LIBS}
                                        ${CMAKE_DL_LIBS})
  add_test(NAME q4t_tests COMMAND q4t_tests)

  # These research replays require retained private raw input or a caller-
  # supplied new evidence directory. Keep their original assertions and run
  # them only through an explicit target with the recorded fixture protocol.
  foreach(fixture IN ITEMS mtp_projection_path mtp_moe_path)
    add_executable(q4t_${fixture}_diagnostic EXCLUDE_FROM_ALL
      tests/test_main.cpp tests/${fixture}_test.cpp)
    target_include_directories(q4t_${fixture}_diagnostic PRIVATE include)
    target_link_libraries(q4t_${fixture}_diagnostic PRIVATE ${Q4T_TEST_LIBS})
  endforeach()

  # Three frozen HC replays explain the old first cross-shape fork. Captures
  # wrap real projection imports only in this explicit diagnostic executable.
  add_executable(q4t_mtp_hc_first_fork EXCLUDE_FROM_ALL
    tests/test_main.cpp tests/mtp_hc_first_fork_test.cpp)
  target_include_directories(q4t_mtp_hc_first_fork PRIVATE include)
  target_link_libraries(q4t_mtp_hc_first_fork PRIVATE ${Q4T_TEST_LIBS})
  target_link_options(q4t_mtp_hc_first_fork PRIVATE
    LINKER:--wrap=_ZN3q4t5model7Bf16GevEPKtS2_PtiifP11CUstream_st
    LINKER:--wrap=cublasLtMatmul)


  # Shared MTP ownership contract retained across verifier replacement.
  add_executable(q4t_mtp_lifecycle tests/mtp_lifecycle_test.cpp)
  target_include_directories(q4t_mtp_lifecycle PRIVATE include)
  target_link_libraries(q4t_mtp_lifecycle PRIVATE ${Q4T_TEST_LIBS})
  target_link_options(q4t_mtp_lifecycle PRIVATE
    LINKER:--wrap=cudaMalloc LINKER:--wrap=cudaFree
    LINKER:--wrap=cudaStreamSynchronize)

  add_executable(q4t_vision_contract EXCLUDE_FROM_ALL
    tools/serve_media_failure/vision_contract.cpp)
  target_include_directories(q4t_vision_contract PRIVATE include)
  target_link_libraries(q4t_vision_contract PRIVATE ${Q4T_TEST_LIBS})
  target_link_options(q4t_vision_contract PRIVATE
    LINKER:--wrap=cudaMalloc LINKER:--wrap=cudaFree
    LINKER:--wrap=cudaMemcpy LINKER:--wrap=cudaMemcpyAsync
    LINKER:--wrap=cudaStreamSynchronize LINKER:--wrap=_Znwm)
  add_executable(q4t_vision_upload EXCLUDE_FROM_ALL
    tools/verify/inference_metadata/vision_load_test.cpp)
  target_include_directories(q4t_vision_upload PRIVATE include)
  target_link_libraries(q4t_vision_upload PRIVATE ${Q4T_TEST_LIBS})
  target_link_options(q4t_vision_upload PRIVATE LINKER:--wrap=cudaMemcpyAsync)

  add_executable(q4t_host_memory_contract EXCLUDE_FROM_ALL
    tools/serve_media_failure/host_contract.cpp src/server/http_response.cpp
    src/server/finite_response.cpp src/server/embedding_metadata.cpp
    src/server/client_policy.cpp src/io/json.cpp
    src/vision/media_plan.cpp
    src/vision/processor.cpp
    ${Q4T_RASTER_SOURCES})
  target_include_directories(q4t_host_memory_contract PRIVATE include third_party)
  target_compile_options(q4t_host_memory_contract PRIVATE
    -Wall -Wextra -Werror -ffunction-sections -fdata-sections)
  target_link_libraries(q4t_host_memory_contract PRIVATE Threads::Threads)
  target_link_options(q4t_host_memory_contract PRIVATE
    LINKER:--gc-sections LINKER:--wrap=malloc
    LINKER:--wrap=realloc LINKER:--wrap=free LINKER:--wrap=send)

  add_executable(q4t_progress_media_tests EXCLUDE_FROM_ALL
    tests/test_main.cpp tests/vision_progress_test.cpp
    src/vision/media_plan.cpp src/vision/processor.cpp
    ${Q4T_RASTER_SOURCES})
  target_include_directories(q4t_progress_media_tests PRIVATE include third_party)
  target_compile_options(q4t_progress_media_tests PRIVATE -Wall -Wextra -Werror)
  target_link_libraries(q4t_progress_media_tests PRIVATE Threads::Threads)

  # Repeatable real-CUDA copy contract; no checkpoint or private input.
  add_executable(q4t_mtp_position_copy
    tests/mtp_position_copy_test.cpp)
  target_include_directories(q4t_mtp_position_copy PRIVATE include)
  target_link_libraries(q4t_mtp_position_copy PRIVATE CUDA::cudart)
  add_test(NAME q4t_mtp_position_copy COMMAND q4t_mtp_position_copy)
  set_tests_properties(q4t_mtp_position_copy PROPERTIES
    TIMEOUT 180 LABELS cuda RESOURCE_LOCK q4t_cuda)


endif()

# Host-only release-contract slice; the exact required list rejects absent
# tokenizer registration. No CUDA/model GPU tests run.
if(Q4T_BUILD_TESTS)
  include(cmake/HostTestSources.cmake)
  include(cmake/NativeVadTests.cmake)
  include(cmake/NativeSpeakerTests.cmake)
  include(cmake/NativeSeparatorTests.cmake)
  include(cmake/NativeTtsTests.cmake)
  add_executable(q4t_aligner_contract_tests EXCLUDE_FROM_ALL
    tests/test_main.cpp tests/aligner_config_test.cpp tests/aligner_asset_test.cpp
    src/audio/asr_config.cpp src/audio/aligner_config.cpp src/io/json.cpp)
  target_include_directories(q4t_aligner_contract_tests PRIVATE include)
  target_compile_options(q4t_aligner_contract_tests PRIVATE
    -Wall -Wextra -Werror)
  add_executable(q4t_asr_contract_tests EXCLUDE_FROM_ALL
    tests/test_main.cpp tests/asr_config_test.cpp tests/asr_asset_test.cpp
    src/audio/asr_config.cpp src/io/json.cpp)
  target_include_directories(q4t_asr_contract_tests PRIVATE include)
  target_compile_options(q4t_asr_contract_tests PRIVATE -Wall -Wextra -Werror)
  add_executable(q4t_aligner_layout_tests EXCLUDE_FROM_ALL
    tests/test_main.cpp tests/aligner_layout_test.cpp tests/asr_layout_test.cpp
    src/audio/asr_config.cpp src/audio/aligner_config.cpp
    src/audio/asr_layout.cpp src/audio/aligner_layout.cpp src/io/json.cpp
    src/model/embedding_layout.cpp src/model/embedding_config.cpp)
  target_include_directories(q4t_aligner_layout_tests PRIVATE include)
  target_compile_options(q4t_aligner_layout_tests PRIVATE -Wall -Wextra -Werror)
  add_executable(q4t_asr_layout_tests EXCLUDE_FROM_ALL
    tests/test_main.cpp tests/asr_layout_test.cpp
    src/audio/asr_layout.cpp src/audio/asr_config.cpp src/io/json.cpp
    src/model/embedding_layout.cpp src/model/embedding_config.cpp)
  target_include_directories(q4t_asr_layout_tests PRIVATE include)
  target_compile_options(q4t_asr_layout_tests PRIVATE -Wall -Wextra -Werror)
  add_executable(q4t_asr_feature_tests EXCLUDE_FROM_ALL
    tests/test_main.cpp tests/asr_features_test.cpp src/audio/features.cpp)
  target_include_directories(q4t_asr_feature_tests PRIVATE include)
  target_compile_options(q4t_asr_feature_tests PRIVATE -Wall -Wextra -Werror)
  find_package(Threads REQUIRED)
  include(cmake/ModelAssetTests.cmake)
  add_executable(q4t_host_tests ${Q4T_HOST_TEST_SOURCES})
  target_compile_definitions(q4t_host_tests PRIVATE Q4T_GRAMMAR_PROCESS_TESTS=1)
  q4t_link_structured_output(q4t_host_tests)
  q4t_link_fetch_tls(q4t_host_tests)
  q4t_link_native_documents(q4t_host_tests)
  q4t_link_native_programmatic(q4t_host_tests)
  target_include_directories(q4t_host_tests PRIVATE include)
  target_include_directories(q4t_host_tests SYSTEM PRIVATE third_party)
  target_include_directories(q4t_host_tests PRIVATE ${Q4T_CHAT_PROTOCOL_INCLUDE_DIR})
  target_link_libraries(q4t_host_tests PRIVATE q4t_io Threads::Threads ${CMAKE_DL_LIBS})
  if(TARGET q4t_text)
    add_executable(q4t_aligner_postprocess_tests EXCLUDE_FROM_ALL
      tests/test_main.cpp tests/aligner_postprocess_test.cpp)
    target_link_libraries(q4t_aligner_postprocess_tests PRIVATE q4t_alignment_words)
    target_compile_options(q4t_aligner_postprocess_tests PRIVATE
      -Wall -Wextra -Werror)
    add_executable(q4t_asr_tokenizer_tests EXCLUDE_FROM_ALL
      tests/test_main.cpp tests/asr_tokenizer_test.cpp
      tests/aligner_tokenizer_test.cpp
      tests/embedding_contract_test.cpp src/model/embedding_config.cpp
      src/model/embedding_layout.cpp)
    target_link_libraries(q4t_asr_tokenizer_tests PRIVATE q4t_text)
    target_compile_options(q4t_asr_tokenizer_tests PRIVATE
      -Wall -Wextra -Werror)
    target_sources(q4t_host_tests PRIVATE tests/text_tokenizer_test.cpp
      tests/server_embedding_assets_test.cpp src/server/embedding_assets.cpp
      src/server/model_assets.cpp
      src/model/embedding_config.cpp src/model/embedding_layout.cpp)
    target_compile_definitions(q4t_host_tests PRIVATE
      Q4T_EMBEDDING_ASSET_WORKER_ENTRY=1)
    target_link_libraries(q4t_host_tests PRIVATE q4t_text)
    add_executable(q4t_embedding_contract_tests EXCLUDE_FROM_ALL
      tests/embedding_contract_test.cpp tests/test_main.cpp
      src/model/embedding_config.cpp src/model/embedding_layout.cpp)
    target_link_libraries(q4t_embedding_contract_tests PRIVATE q4t_text)
    target_compile_options(q4t_embedding_contract_tests PRIVATE
      -Wall -Wextra -Werror)
    add_executable(q4t_http_lifecycle_tests
      tools/serve_reliability/http_lifecycle_test.cpp tests/test_main.cpp
      tools/serve_reliability/admission_contract_test.cpp
      src/runtime/system_memory.cpp src/server/memory_admission.cpp
      src/server/chat_memory.cpp
      src/server/chat_device_memory.cpp
      src/server/chat_health.cpp
      src/server/chat_admission.cpp
      src/server/grammar_process.cpp
      src/server/chat_http.cpp src/server/http_request.cpp
      src/server/client_policy.cpp src/server/client_rate_state.cpp
      src/server/client_request.cpp
      src/trace/sha256.cpp
      src/server/input_contract.cpp src/server/output_schema.cpp
      src/server/schema_graph.cpp src/server/schema_decimal.cpp
      src/server/custom_tools.cpp
      src/server/http_response.cpp src/trace/router_trace.cpp)
    target_include_directories(q4t_http_lifecycle_tests PRIVATE
      include ${CUDAToolkit_INCLUDE_DIRS})
    target_compile_definitions(q4t_http_lifecycle_tests PRIVATE
      Q4T_SERVE_FAULT_INJECTION=1)
    target_link_libraries(q4t_http_lifecycle_tests PRIVATE
      q4t_io q4t_text Threads::Threads)
    add_test(NAME q4t_http_lifecycle COMMAND q4t_http_lifecycle_tests)
    set_tests_properties(q4t_http_lifecycle PROPERTIES TIMEOUT 30)
  endif()
  add_test(NAME q4t_host_contracts COMMAND q4t_host_tests --required-list
    ${CMAKE_CURRENT_SOURCE_DIR}/tools/release/required_host_tests.txt)
  add_test(NAME q4t_scheduler_submission_contracts
    COMMAND q4t_host_tests scheduler_submission_)
  set_tests_properties(q4t_scheduler_submission_contracts PROPERTIES
    TIMEOUT 180)
endif()

# q4t_moe_gemm_bench — per-row grouped NVFP4 GEMM (verify T=4 shapes) vs
# DRAM floor; characterizes the moe_decode.cu grouped path per call.
add_executable(q4t_moe_gemm_bench tools/moe_gemm_bench.cu)
target_include_directories(q4t_moe_gemm_bench PRIVATE include)
target_link_libraries(q4t_moe_gemm_bench PRIVATE q4t_quant CUDA::cudart CUDA::cublasLt)

# q4t_moe_gemm_grouped_bench — expert-grouped vs per-row grouped NVFP4 GEMM
# (verify T=4 shapes); characterizes the weight-traffic headroom of grouping
# (token,slot) rows by expert before the grouped GEMM.
add_executable(q4t_moe_gemm_grouped_bench tools/moe_gemm_grouped_bench.cu)
target_include_directories(q4t_moe_gemm_grouped_bench PRIVATE include)
target_link_libraries(q4t_moe_gemm_grouped_bench PRIVATE q4t_quant CUDA::cudart CUDA::cublasLt)

# Independent parent/candidate metadata lifecycle fixture; never a serve hook.
add_executable(q4t_load_source_test EXCLUDE_FROM_ALL
  tools/verify/inference_metadata/load_source_test.cpp)
target_link_libraries(q4t_load_source_test PRIVATE q4t_io)
target_link_options(q4t_load_source_test PRIVATE
  LINKER:--wrap=cudaMemcpyAsync LINKER:--wrap=cudaStreamSynchronize)

add_executable(q4t_metadata_replay EXCLUDE_FROM_ALL
  tools/verify/inference_metadata/model_replay.cpp)
target_include_directories(q4t_metadata_replay PRIVATE include)
target_link_libraries(q4t_metadata_replay PRIVATE q4t_model)

add_executable(q4t_metadata_bounds EXCLUDE_FROM_ALL
  tools/verify/inference_metadata/model_bounds.cpp)
target_include_directories(q4t_metadata_bounds PRIVATE include)
target_link_libraries(q4t_metadata_bounds PRIVATE q4t_model)
target_compile_options(q4t_metadata_bounds PRIVATE -Wall -Wextra -Werror)

# Host-only validation of real metadata entry guards (no model loading).
add_executable(q4t_metadata_batch_entry EXCLUDE_FROM_ALL
  tools/verify/inference_metadata/batch_entry_test.cpp)
target_include_directories(q4t_metadata_batch_entry PRIVATE include)
target_link_libraries(q4t_metadata_batch_entry PRIVATE q4t_model)
target_compile_options(q4t_metadata_batch_entry PRIVATE -Wall -Wextra -Werror)

add_executable(q4t_metadata_batch_replay EXCLUDE_FROM_ALL
  tools/verify/inference_metadata/batch_replay.cpp)
target_include_directories(q4t_metadata_batch_replay PRIVATE include)
target_link_libraries(q4t_metadata_batch_replay PRIVATE q4t_model)
target_compile_options(q4t_metadata_batch_replay PRIVATE -Wall -Wextra -Werror)

# Explicit independent-head diagnostics, never run by a default build.
add_executable(q4t_subset_contract EXCLUDE_FROM_ALL tools/mtp_subset/contract.cpp)
target_link_libraries(q4t_subset_contract PRIVATE q4t_model)
add_executable(q4t_subset_replay EXCLUDE_FROM_ALL
  tests/test_main.cpp tools/mtp_subset/replay.cpp)
target_link_libraries(q4t_subset_replay PRIVATE q4t_model q4t_text q4t_runtime)

add_executable(q4t_subset_states EXCLUDE_FROM_ALL tests/test_main.cpp
  tests/mtp_spec_accept_states_test.cpp tests/mtp_spec_multi_test.cpp)
target_link_libraries(q4t_subset_states PRIVATE q4t_model q4t_runtime)
add_executable(q4t_subset_read EXCLUDE_FROM_ALL tools/mtp_subset/read.cpp)
target_link_libraries(q4t_subset_read PRIVATE q4t_model)

# CPU-only SHA contracts, invoked after the HTTP gate for startup optimization.
add_executable(q4t_sha256_contract EXCLUDE_FROM_ALL
  tools/verify/sha256_contract.cpp src/trace/sha256.cpp)
target_include_directories(q4t_sha256_contract PRIVATE include)
target_compile_definitions(q4t_sha256_contract PRIVATE Q4T_SHA256_TESTING=1)
target_compile_options(q4t_sha256_contract PRIVATE -Wall -Wextra)

find_package(Threads REQUIRED)
add_executable(q4t_session_storage_contract EXCLUDE_FROM_ALL
  tools/session_cache/storage_contract.cpp src/server/session_cache.cpp
  src/server/cache_io.cpp src/server/cache_worker.cpp
  src/server/grammar_process.cpp src/server/worker_io_broker.cpp
  src/trace/sha256.cpp)
target_compile_definitions(q4t_session_storage_contract PRIVATE
  Q4T_GRAMMAR_PROCESS_TESTS=1)
target_link_libraries(q4t_session_storage_contract PRIVATE Threads::Threads)
target_include_directories(q4t_session_storage_contract PRIVATE include)
target_compile_options(q4t_session_storage_contract PRIVATE -Wall -Wextra)

# Pure host buffers and actual SSD storage; no CUDA/model execution.
add_executable(q4t_session_target_contract EXCLUDE_FROM_ALL
  tests/test_main.cpp tests/server_session_target_test.cpp)
target_link_libraries(q4t_session_target_contract PRIVATE q4t_server)
target_compile_definitions(q4t_session_target_contract PRIVATE
  Q4T_CACHE_WORKER_ENTRY=1)
target_compile_options(q4t_session_target_contract PRIVATE -Wall -Wextra)

add_executable(q4t_prefix_storage_contract EXCLUDE_FROM_ALL
  tools/prefix_cache/storage_contract.cpp src/server/session_cache.cpp
  src/server/cache_io.cpp src/server/cache_worker.cpp
  src/server/grammar_process.cpp src/server/worker_io_broker.cpp
  src/trace/sha256.cpp)
target_compile_definitions(q4t_prefix_storage_contract PRIVATE
  Q4T_GRAMMAR_PROCESS_TESTS=1)
target_link_libraries(q4t_prefix_storage_contract PRIVATE
  Threads::Threads q4t_server)
target_include_directories(q4t_prefix_storage_contract PRIVATE include)
target_compile_options(q4t_prefix_storage_contract PRIVATE -Wall -Wextra)

add_executable(q4t_incremental_storage_contract EXCLUDE_FROM_ALL
  tools/session_incremental/storage_contract.cpp src/server/session_cache.cpp
  src/server/cache_io.cpp src/server/cache_worker.cpp
  src/server/grammar_process.cpp src/server/worker_io_broker.cpp
  src/trace/sha256.cpp)
target_include_directories(q4t_incremental_storage_contract PRIVATE include)
target_compile_definitions(q4t_incremental_storage_contract PRIVATE
  Q4T_GRAMMAR_PROCESS_TESTS=1)
target_link_libraries(q4t_incremental_storage_contract PRIVATE Threads::Threads)
target_compile_options(q4t_incremental_storage_contract PRIVATE -Wall -Wextra)
add_executable(q4t_prefix_state_contract EXCLUDE_FROM_ALL
  tools/prefix_cache/state_contract.cpp)
target_link_libraries(q4t_prefix_state_contract PRIVATE q4t_server)
target_compile_options(q4t_prefix_state_contract PRIVATE -Wall -Wextra)

add_executable(q4t_prefill_scoring_contract EXCLUDE_FROM_ALL
  tools/mtp_prefill_scoring/state_contract.cpp)
target_link_libraries(q4t_prefill_scoring_contract PRIVATE q4t_server)
target_compile_options(q4t_prefill_scoring_contract PRIVATE -Wall -Wextra -Werror)

add_executable(q4t_prefix_seed_contract EXCLUDE_FROM_ALL
  tests/test_main.cpp tests/server_chat_contract_test.cpp
  tools/prefix_seed/policy_contract.cpp)
target_link_libraries(q4t_prefix_seed_contract PRIVATE q4t_server)
target_include_directories(q4t_prefix_seed_contract PRIVATE include)
target_compile_options(q4t_prefix_seed_contract PRIVATE -Wall -Wextra)
