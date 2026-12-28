#include "q4t/server/chat_capabilities.h"

#include <algorithm>
#include <string>
#include <vector>

#include "q4t/audio/tts_generation.h"
#include "q4t/io/json.h"
#include "q4t/server/chat_contract.h"
#include "q4t/server/tts_assets.h"
#include "q4t/server/chat_protocol_identity.h"
#include "q4t/server/file_limits.h"
#include "q4t/server/model_catalog.h"
#include "q4t/server/structured_decoder.h"
#include "q4t/server/sip_call_limits.h"
#include "q4t/server/text_stop.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/vector_stores.h"
#include "q4t/test.h"

namespace {
bool Hash(const std::string& text) {
  return text.size() == 64 && std::all_of(text.begin(), text.end(), [](char c) {
           return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
         });
}
}  // namespace

Q4T_TEST(chat_capabilities_declares_rate_headers_and_policy_versions) {
  q4t::io::Json value;
  Q4T_CHECK(q4t::io::ParseJson(
      q4t::server::ChatCapabilitiesJson("cpu", false, false), &value));
  const auto* governance = value.Find("client_governance");
  Q4T_CHECK(governance && governance->GetString("managed_handoff") ==
                              "v3_plus_sealed_same_boot_restore");
  const auto* versions = governance->GetArray("policy_versions");
  Q4T_CHECK(versions && versions->array.size() == 4);
  for (size_t i = 0; i < versions->array.size(); ++i)
    Q4T_CHECK(versions->array[i].IsNumber() &&
              versions->array[i].number == i + 1);
  const auto* feedback = governance->Find("rate_limit_headers");
  Q4T_CHECK(feedback &&
            feedback->GetString("unsettled_token_reset") == "omitted");
  const auto* dims = feedback->GetArray("dimensions");
  const auto* fields = feedback->GetArray("fields");
  Q4T_CHECK(dims && dims->array.size() == 2 &&
            dims->array[0].str == "requests" && dims->array[1].str == "tokens");
  Q4T_CHECK(fields && fields->array.size() == 3 &&
            fields->array[0].str == "limit" &&
            fields->array[1].str == "remaining" &&
            fields->array[2].str == "reset");
  return true;
}

Q4T_TEST(chat_capabilities_reports_live_calls_and_credential_scope) {
  using namespace q4t::server;
  q4t::io::Json value;
  Q4T_CHECK(q4t::io::ParseJson(ChatCapabilitiesJson("cpu", false, false), &value));
  const auto* live = value.Find("live");
  Q4T_CHECK(live && live->GetString("sideband") ==
                        "/v1/live/sessions/{session_id}/attach");
  Q4T_CHECK(!live->GetBool("media_readiness_dependency", true));
  Q4T_CHECK(live->GetBool("sip_requires_trunks") &&
            live->GetString("sip_inbound_trunks") == "configured_file");
  const auto* dial = live->Find("sip_outbound");
  Q4T_CHECK(dial && dial->GetString("trunk") == "transport.trunk" &&
            dial->GetString("scheme") == "sips" &&
            dial->GetInt("ring_timeout_seconds") == 180 &&
            dial->GetInt("connected_timeout_seconds") ==
                kSipConnectedLifetime.count());
  const auto* realtime = value.Find("realtime");
  Q4T_CHECK(realtime && realtime->GetArray("pending_execution") &&
            realtime->GetArray("pending_execution")->array.empty());
  const auto* translations = realtime->Find("translations");
  Q4T_CHECK(translations && translations->GetString("calls") ==
                "/v1/realtime/translations/calls" &&
            translations->GetString("webrtc_output") == "remote_audio_track");
  const auto* calls = realtime->Find("calls");
  Q4T_CHECK(calls && calls->GetString("create") == "/v1/realtime/calls");
  const auto* secrets = realtime->Find("client_secrets");
  Q4T_CHECK(secrets && secrets->GetBool("owner_scoped") &&
            !secrets->GetBool("survives_model_restart", true));
  return true;
}

Q4T_TEST(chat_capabilities_vector_management_and_execution_configuration) {
  using namespace q4t::server;
  for (bool enabled : {false, true}) {
    q4t::io::Json value;
    Q4T_CHECK(q4t::io::ParseJson(
        ChatCapabilitiesJson("m", false, true, 0, nullptr, enabled), &value));
    const auto* stores = value.Find("vector_stores");
    Q4T_CHECK(stores && stores->GetString("profile") == "q4t-vector-stores-v1");
    for (const auto* field : {"management", "file_content", "file_batches",
                              "search", "execution_requires_native_embedding"})
      Q4T_CHECK(stores->GetBool(field));
    Q4T_CHECK(stores->GetBool("native_embedding_configured") == enabled);
    const auto* retry = stores->Find("write_retry");
    Q4T_CHECK(retry && retry->GetString("header") == "X-Stainless-Retry-Count");
    Q4T_CHECK(retry->GetString("positive_count") ==
              "stored_write_outcome_unknown");
    Q4T_CHECK(!retry->GetBool("search", true));
    Q4T_CHECK(!retry->GetBool("batch_cancel", true));
    Q4T_CHECK(!stores->GetBool("management_requires_native_embedding", true));
    Q4T_CHECK(!stores->GetBool("core_readiness_dependency", true));
    Q4T_CHECK(!stores->GetBool("cloud_score_equivalence", true));
    Q4T_CHECK(stores->GetString("scope") == "authenticated_client");
    Q4T_CHECK(stores->GetInt("max_files_per_store") ==
              static_cast<int64_t>(kVectorStoreFiles));
    Q4T_CHECK(stores->GetInt("search_max_chunks") ==
              static_cast<int64_t>(kVectorSearchChunks));
    Q4T_CHECK(stores->GetInt("search_max_vector_values") ==
              static_cast<int64_t>(kVectorSearchValues));
    Q4T_CHECK(stores->GetInt("search_max_text_bytes") ==
              static_cast<int64_t>(kVectorSearchTextBytes));
  }
  return true;
}

Q4T_TEST(chat_capabilities_native_file_search_conditions_and_output_types) {
  using namespace q4t::server;
  for (bool native : {false, true}) {
    q4t::io::Json value;
    Q4T_CHECK(q4t::io::ParseJson(
        ChatCapabilitiesJson("m", false, true, 0, nullptr, native), &value));
    const auto* response = value.Find("responses");
    const auto* search = response->Find("file_search");
    Q4T_CHECK(search && search->GetString("profile") == "q4t-file-search-v1");
    Q4T_CHECK(search->GetBool("implemented"));
    Q4T_CHECK(search->GetBool("enabled") ==
              (native && kStructuredDecodingAvailable));
    for (const auto* field :
         {"requires_native_embedding", "requires_structured_backend",
          "max_tool_calls", "shared_output_budget", "background", "batch"})
      Q4T_CHECK(search->GetBool(field));
    Q4T_CHECK(!search->GetBool("external_service_required", true));
    Q4T_CHECK(!search->GetBool("history_replays_search", true));
    Q4T_CHECK(
        search->GetInt("max_calls_per_response") ==
            static_cast<int64_t>(ResponsesExecution::kMaxNativeToolCalls) &&
        search->GetInt("max_stores_per_tool") ==
            static_cast<int64_t>(kVectorSearchStores) &&
        search->GetInt("max_queries_per_call") ==
            static_cast<int64_t>(kVectorSearchQueries));
    Q4T_CHECK(search->GetString("results_include") ==
              "file_search_call.results");
    const auto* shell = response->Find("shell");
    Q4T_CHECK(shell && shell->GetString("result_item") == "shell_call_output");
    const auto* hosted = shell->Find("hosted");
    const auto* environments = shell->GetArray("environments");
    Q4T_CHECK(environments && !environments->array.empty() &&
              environments->array.front().str == "local");
    if (hosted) {
      Q4T_CHECK(hosted->GetBool("automatic_execution") &&
                hosted->GetString("network") == "disabled" &&
                shell->GetString("executor") == "by_environment" &&
                environments->array.size() == 3);
    } else {
      Q4T_CHECK(shell->GetString("executor") == "client" &&
                !shell->GetBool("automatic_execution", true) &&
                environments->array.size() == 1);
    }
    const auto* computer = response->Find("computer");
    Q4T_CHECK(computer && computer->GetString("executor") == "client" &&
              !computer->GetBool("automatic_execution", true) &&
              computer->GetString("result_item") == "computer_call_output" &&
              computer->GetArray("variants")->array.size() == 2);
    const auto* items = response->GetArray("output_items");
    constexpr const char* expected[] = {
        "message",          "reasoning",
        "function_call",    "custom_tool_call",
        "local_shell_call", "apply_patch_call",
        "computer_call",
        "shell_call",       "compaction",
        "file_search_call", "web_search_call",
        "tool_search_call", "tool_search_output",
        "program",          "program_output",
        "mcp_list_tools",   "mcp_approval_request",
        "mcp_call",         "code_interpreter_call"};
    Q4T_CHECK(items &&
              items->array.size() == std::size(expected) + (hosted ? 1 : 0));
    for (const auto* type : expected)
      Q4T_CHECK(std::count_if(items->array.begin(), items->array.end(),
                              [&](const auto& item) {
                                return item.IsString() && item.str == type;
                              }) == 1);
  }
  return true;
}

Q4T_TEST(chat_capabilities_mcp_native_execution_and_recovery_boundaries) {
  using namespace q4t::server;
  q4t::io::Json value;
  Q4T_CHECK(q4t::io::ParseJson(ChatCapabilitiesJson("m", false, true), &value));
  const auto* responses = value.Find("responses");
  const auto* mcp = responses->Find("mcp");
  Q4T_CHECK(mcp && mcp->GetString("profile") == "q4t-native-mcp-v1");
  Q4T_CHECK(mcp->GetBool("enabled") && mcp->GetBool("native_tunnel_agent") &&
            mcp->GetBool("authenticated_continuation") &&
            mcp->GetBool("encrypted_session_state"));
  Q4T_CHECK(mcp->GetString("approval_default") == "always");
  Q4T_CHECK(mcp->GetBool("native_provider_adapters") &&
            mcp->GetString("connector_transport") ==
                "native_or_deployment_mapped_mcp");
  const auto* providers = mcp->GetArray("native_provider_ids");
  Q4T_CHECK(providers && providers->array.size() == 8 &&
            providers->array[0].str == "connector_googlecalendar" &&
            providers->array[1].str == "connector_googledrive" &&
            providers->array[2].str == "connector_gmail" &&
            providers->array[3].str == "connector_outlookcalendar" &&
            providers->array[4].str == "connector_outlookemail" &&
            providers->array[5].str == "connector_microsoftteams" &&
            providers->array[6].str == "connector_sharepoint" &&
            providers->array[7].str == "connector_dropbox");
  for (const auto* field :
       {"automatic_tool_replay", "model_restart_on_error",
        "core_readiness_dependency", "external_agent_required"})
    Q4T_CHECK(!mcp->GetBool(field, true));
  Q4T_CHECK(responses->Find("programmatic_tools")
                ->Find("tool_types")
                ->GetBool("mcp"));
  return true;
}

Q4T_TEST(chat_capabilities_files_separates_capacity_storage_and_consumption) {
  q4t::io::Json value;
  Q4T_CHECK(q4t::io::ParseJson(
      q4t::server::ChatCapabilitiesJson("m", false, true), &value));
  const auto* files = value.Find("files");
  Q4T_CHECK(files && files->GetString("profile") == "q4t-files-v1");
  const auto* retry = value.Find("file_resource_retry");
  Q4T_CHECK(retry && retry->GetString("header") == "X-Stainless-Retry-Count");
  Q4T_CHECK(retry->GetString("positive_count") ==
            "stored_write_outcome_unknown");
  for (auto field : {"file_delete", "skill_writes", "container_writes"})
    Q4T_CHECK(retry->GetBool(field));
  for (auto section : {"files", "uploads"}) {
    const auto* group = value.Find(section);
    const auto* receipt = group ? group->Find("creation_receipt") : nullptr;
    Q4T_CHECK(receipt &&
              receipt->GetString("header") == "Idempotency-Key" &&
              receipt->GetString("lookup_query") == "q4t_replay_only=true" &&
              receipt->GetInt("retention_seconds") == 86400 &&
              receipt->GetString("missing_receipt") ==
                  "stored_write_outcome_unknown");
  }
  for (const auto* field :
       {"create", "retrieve", "list", "delete", "content", "multipart",
        "binary_streaming", "legacy_limits_preserved",
        "storage_quota_separate"})
    Q4T_CHECK(files->GetBool(field));
  Q4T_CHECK(files->GetInt("max_file_bytes") ==
                static_cast<int64_t>(q4t::server::kFileBytes) &&
            files->GetInt("max_wire_bytes") ==
                static_cast<int64_t>(q4t::server::kFileWireBytes) &&
            !files->GetBool("core_readiness_dependency") &&
            !files->GetBool("file_resolution_pending"));
  Q4T_CHECK(files->GetArray("purposes")->array.size() == 6);
  const auto* inputs = value.Find("file_inputs");
  Q4T_CHECK(inputs &&
            inputs->GetString("policy_profile") == "q4t-file-input-policy-v1" &&
            inputs->GetString("configuration_endpoint") == "/v1/config" &&
            inputs->GetString("configuration_field") == "file_inputs" &&
            inputs->GetBool("policy_check_cli") &&
            !inputs->GetBool("request_override"));
  return true;
}

Q4T_TEST(chat_capabilities_native_video_separates_model_and_codec_readiness) {
  for (bool media : {false, true}) {
    for (bool mtp : {false, true}) {
      q4t::io::Json caps;
      Q4T_CHECK(q4t::io::ParseJson(
          q4t::server::ChatCapabilitiesJson("m", media, mtp), &caps));
      const auto* video = caps.Find("file_inputs")->Find("native_video");
      Q4T_CHECK(video &&
                video->GetString("profile") == "q4t-native-video-input-v1");
      Q4T_CHECK(video->GetBool("model_media_enabled") == media);
      const auto* layers = video->Find("active_track_composition");
      Q4T_CHECK(layers && layers->GetString("graphics_mode") == "copy" &&
                layers->GetString("layer_order") == "lower-in-front" &&
                layers->GetString("alternate_group") == "lowest-enabled-id" &&
                layers->GetString("timeline") == "movie" &&
                layers->GetString("background") == "black" &&
                layers->GetString("frozen_conversion") ==
                    "q4t.cpu_video_png.v9");
      const auto* modes = layers->GetArray("graphics_modes");
      Q4T_CHECK(modes && modes->array.size() == 9 &&
                modes->array.back().str == "straightAlphaBlend" &&
                layers->GetString("graphics_conversion") ==
                    "q4t.cpu_video_png.v10");
      const auto* grid = video->Find("track_display_size");
      const auto* regions = video->Find("region_clipping");
      Q4T_CHECK(grid && grid->GetString("source") == "quicktime-tkhd-fixed16" &&
                grid->GetString("fractional_sampling") ==
                    "pixel-center-bilinear16" &&
                grid->GetBool("clips_optional") &&
                grid->GetString("frozen_conversion") == "q4t.cpu_video_png.v8");
      Q4T_CHECK(regions && regions->GetString("frozen_conversion") ==
                               "q4t.cpu_video_png.v7");
      Q4T_CHECK(video->GetBool("runtime_codec_checked_on_request") &&
                video->GetBool("shared_work_budget") &&
                video->GetBool("timestamps") &&
                video->GetBool("source_orientation") &&
                video->GetBool("square_pixel_display") &&
                !video->GetBool("requires_mtp_disabled", true));
      Q4T_CHECK(video->GetString("decode_strategy") == "target_model");
      for (const auto* key :
           {"full_timeline_in_model", "frozen_replay_requires_codec",
            "external_program_required", "core_readiness_dependency"})
        Q4T_CHECK(!video->GetBool(key, true));
      Q4T_CHECK(video->GetString("input_type") == "input_file");
      const auto* containers = video->GetArray("containers");
      const auto* codecs = video->GetArray("codecs");
      constexpr std::string_view expected[] = {
          "h264", "vp8", "vp9", "quicktime-raw-argb", "hevc", "av1"};
      constexpr std::string_view formats[] = {"mp4", "webm", "mov", "mkv"};
      Q4T_CHECK(containers && std::ranges::equal(containers->array, formats, {},
                                                 &q4t::io::Json::str));
      Q4T_CHECK(codecs && std::ranges::equal(codecs->array, expected, {},
                                             &q4t::io::Json::str));
#ifdef Q4T_HAVE_GSTREAMER_HEADERS
      Q4T_CHECK(video->GetBool("decoder_compiled"));
#else
      Q4T_CHECK(!video->GetBool("decoder_compiled", true));
#endif
    }
  }
  return true;
}

Q4T_TEST(chat_capabilities_transport_observation_contract) {
  q4t::io::Json caps;
  Q4T_CHECK(q4t::io::ParseJson(
      q4t::server::ChatCapabilitiesJson("m", false, true), &caps));
  const auto* observation = caps.Find("observability");
  Q4T_CHECK(observation && observation->GetInt("version") == 5);
  Q4T_CHECK(observation->GetBool("business_connections_exclude_observation"));
  Q4T_CHECK(observation->GetString("connection_rejections") ==
            "q4t_connection_rejections_total");
  const auto* http = caps.Find("http");
  Q4T_CHECK(http && http->GetInt("control_reserved_connections") == 4 &&
            http->GetInt("observation_reserved_connections") == 4);
  Q4T_CHECK(http->GetString("connection_profile") == "q4t-http-partitions-v2");
  Q4T_CHECK(http->GetBool("connection_reuse"));
  Q4T_CHECK(http->GetBool("chunked_requests"));
  Q4T_CHECK(http->GetInt("keep_alive_max_requests") == 100);
  Q4T_CHECK(http->GetInt("keep_alive_idle_ms") == 5000);
  Q4T_CHECK(http->GetString("expect_continue") ==
            "after_authentication_and_admission");
  Q4T_CHECK(http->GetString("sse_http11_framing") == "chunked");
  Q4T_CHECK(http->GetString("request_identity") ==
            "reauthenticate_each_request");
  Q4T_CHECK(http->GetString("truncated_stream") == "close_without_replay");
  Q4T_CHECK(http->GetBool("observation_during_drain") &&
            http->GetBool("reservation_excludes_unclassified_header_flood"));
  const auto* routes = http->GetArray("observation_routes");
  Q4T_CHECK(routes && routes->array.size() == 13);
  Q4T_CHECK(observation->GetString("http_receive_failures") ==
            "q4t_http_receive_failures_total");
  Q4T_CHECK(observation->GetString("http_write_failures") ==
            "q4t_http_write_failures_total");
  Q4T_CHECK(observation->GetString("transport_counts") ==
            "first_receive_and_write_failure_per_request");
  Q4T_CHECK(observation->GetString("transport_publication") ==
            "after_heartbeat_join");
  Q4T_CHECK(observation->GetBool("receive_excludes_business_validation"));
  Q4T_CHECK(observation->GetString("body_capacity_error") ==
            "body_capacity_exhausted");
  return true;
}

Q4T_TEST(chat_capabilities_text_stop_profile) {
  q4t::io::Json caps;
  Q4T_CHECK(q4t::io::ParseJson(
      q4t::server::ChatCapabilitiesJson("m", false, true), &caps));
  const auto* stop = caps.Find("text_stop");
  Q4T_CHECK(stop &&
            stop->GetString("profile") == q4t::server::kTextStopProfile);
  Q4T_CHECK(stop->GetInt("max_strings", 0) == 4);
  Q4T_CHECK(stop->GetInt("max_utf8_bytes", 0) == 256);
  Q4T_CHECK(stop->GetBool("constrained_output") ==
            q4t::server::kStructuredDecodingAvailable);
  Q4T_CHECK(stop->GetBool("state_cache"));
  Q4T_CHECK(stop->GetString("constrained_terminal") ==
            "validate_visible_complete_values_and_receipts");
  Q4T_CHECK(stop->GetString("private_cache_boundary") ==
            "complete_prompt_before_generation");
  return true;
}

Q4T_TEST(chat_capabilities_preflight_contract) {
  q4t::io::Json caps;
  Q4T_CHECK(q4t::io::ParseJson(
      q4t::server::ChatCapabilitiesJson("m", false, true), &caps));
  const auto* preflight = caps.Find("preflight");
  Q4T_CHECK(preflight && preflight->GetString("profile") == "q4t-preflight-v1");
  Q4T_CHECK(preflight->GetString("endpoint") == "/v1/chat/preflight");
  Q4T_CHECK(preflight->GetString("config_endpoint") == "/v1/config");
  Q4T_CHECK(preflight->GetBool("shares_chat_planning"));
  Q4T_CHECK(!preflight->GetBool("executes_model", true));
  Q4T_CHECK(!preflight->GetBool("compiles_grammar", true));
  Q4T_CHECK(!preflight->GetBool("reserves_slot", true));
  return true;
}

Q4T_TEST(chat_capabilities_identity) {
  q4t::io::Json caps;
  Q4T_CHECK(q4t::io::ParseJson(
                q4t::server::ChatCapabilitiesJson("m", false, false), &caps)
                .ok());
  Q4T_CHECK(caps.GetString("object") == "q4t.capabilities");
  Q4T_CHECK(caps.GetInt("schema_version") == 1);
  Q4T_CHECK(caps.GetBool("implementation_only"));
  Q4T_CHECK(!caps.GetBool("release_attestation", true));
  Q4T_CHECK(caps.GetString("protocol_source_sha256") ==
            q4t::server::identity::kProtocol);
  Q4T_CHECK(Hash(caps.GetString("protocol_source_sha256")));
  const auto* templ = caps.Find("template");
  Q4T_CHECK(templ && templ->IsObject());
  Q4T_CHECK(templ->GetString("id") == "qwen4_exp-openai-v3");
  Q4T_CHECK(templ->GetString("message_profile") == "qwen3.8-openai-v4");
  Q4T_CHECK(templ->GetString("developer_mapping") == "system");
  Q4T_CHECK(templ->GetBool("mixed_instruction_roles"));
  Q4T_CHECK(templ->GetBool("refusal_history"));
  Q4T_CHECK(!templ->GetBool("user_message_required", true));
  const auto* reasoning = caps.Find("reasoning");
  Q4T_CHECK(reasoning && reasoning->GetString("profile") == "q4t-reasoning-v1");
  Q4T_CHECK(reasoning->GetString("default_field") == "reasoning_content");
  Q4T_CHECK(reasoning->GetBool("include_default"));
  Q4T_CHECK(reasoning->GetBool("options_require_parsed_messages"));
  Q4T_CHECK(reasoning->GetBool("thinking_token_budget"));
  Q4T_CHECK(reasoning->GetString("budget_profile") == "q4t-thinking-v1");
  Q4T_CHECK(reasoning->GetInt("max_forced_closure_tokens") == 14);
  Q4T_CHECK(templ->GetString("message_name") == "json_quoted_participant");
  Q4T_CHECK(templ->GetInt("name_max_bytes") == 4096);
  for (const auto* key : {"reference_sha256", "renderer_source_sha256",
                          "tool_history_source_sha256", "fixture_sha256"})
    Q4T_CHECK(Hash(templ->GetString(key)));
  return true;
}

Q4T_TEST(chat_capabilities_option_contract) {
  q4t::io::Json caps;
  Q4T_CHECK(q4t::io::ParseJson(
                q4t::server::ChatCapabilitiesJson("m", false, true), &caps)
                .ok());
  const auto* tools = caps.Find("tools");
  Q4T_CHECK(tools && tools->IsObject());
  const auto* chat = caps.Find("chat");
  Q4T_CHECK(chat && chat->GetString("sampling_profile") == "q4t-sampling-v1");
  Q4T_CHECK(chat->GetBool("stream_include_obfuscation") &&
            chat->GetBool("stream_obfuscation_default"));
  const auto* verbosity = chat->GetArray("verbosity");
  Q4T_CHECK(verbosity && verbosity->array.size() == 3 &&
            verbosity->array[0].str == "low" &&
            verbosity->array[1].str == "medium" &&
            verbosity->array[2].str == "high");
  const auto* style = caps.Find("template");
  Q4T_CHECK(style && style->GetString("reasoning_effort_default") == "medium" &&
            style->GetString("effort_adaptation") == "native_guidance" &&
            style->GetBool("none_disables_thinking"));
  const auto* efforts = style->GetArray("reasoning_effort");
  Q4T_CHECK(efforts && efforts->array.size() == 7);
  size_t effort_index = 0;
  for (const auto* effort :
       {"none", "minimal", "low", "medium", "high", "xhigh", "max"})
    Q4T_CHECK(efforts->array[effort_index++].str == effort);
  Q4T_CHECK(chat->GetInt("temperature_default") == 1 &&
            chat->GetInt("choices") == 128 && chat->GetBool("logprobs") &&
            chat->GetInt("top_logprobs_max") == 20);
  Q4T_CHECK(caps.Find("chat")->GetString("stream_tool_arguments") ==
            "incremental");
  Q4T_CHECK(caps.Find("chat")->GetString("tool_execution_barrier") ==
            "successful_terminal_and_eof");
  const auto* choices = tools->GetArray("tool_choice");
  const bool backend = q4t::server::kStructuredDecodingAvailable;
  Q4T_CHECK(choices && choices->array.size() == (backend ? 5 : 1));
  Q4T_CHECK(choices->array[0].IsString() && choices->array[0].str == "auto");
  Q4T_CHECK(tools->GetBool("strict") == backend);
  Q4T_CHECK(tools->GetBool("constrained_decoding") == backend);
  const auto* structured = caps.Find("structured_output");
  Q4T_CHECK(structured && structured->GetBool("available") == backend);
  Q4T_CHECK(structured->GetString("schema_profile") == "q4t-json-schema-v2");
  Q4T_CHECK(structured->GetString("stream_payload") ==
            "incremental_provisional_until_success_terminal_and_eof");
  Q4T_CHECK(structured->GetString("json_with_tools") ==
            "json_content_or_tool_calls");
  Q4T_CHECK(structured->GetInt("max_schema_depth") == 10);
  Q4T_CHECK(structured->GetInt("max_schema_properties") == 5000);
  Q4T_CHECK(structured->GetInt("max_tools") == 128);
  Q4T_CHECK(structured->GetBool("exact_decimal_data"));
  Q4T_CHECK(structured->GetBool("session_cache") &&
            structured->GetBool("prefix_cache"));
  Q4T_CHECK(structured->GetString("cache_layout") == "target_only");
  const auto* resources = structured->Find("resources");
  Q4T_CHECK(resources && resources->GetInt("active_limit") == 1);
  Q4T_CHECK(resources->GetInt("cleanup_timeout_ms") ==
            q4t::server::kGrammarCleanupMilliseconds);
  Q4T_CHECK(resources->GetBool("unreaped_counts_toward_capacity"));
  Q4T_CHECK(resources->GetString("shutdown") == "bounded_kill_then_owned_reap");
  Q4T_CHECK(resources->GetString("deferred_owner") == "process");
  Q4T_CHECK(!resources->GetBool("deferred_request_callbacks", true));
  Q4T_CHECK(!structured->GetBool("cleanup_pending", true));
  Q4T_CHECK(resources->GetString("terminal_handoff") ==
            "wait_for_cleanup_with_request_cancellation");
  Q4T_CHECK(resources->GetString("handoff_waiter_bound") ==
            "max_inflight_requests");
  Q4T_CHECK(structured->GetString("backend") == "q4t_native");
  Q4T_CHECK(structured->GetString("backend_revision") ==
            q4t::server::kGrammarRevision);
  Q4T_CHECK(!structured->GetBool("mtp", true));
  Q4T_CHECK(resources && resources->GetBool("compile_interruptible"));
  Q4T_CHECK(resources->GetInt("worker_address_space_bytes") ==
            q4t::server::kGrammarAddressSpaceLimit);
  Q4T_CHECK(!resources->GetBool("whole_server_ram_limit", true));
  for (const auto* choice : {"auto", "none", "required"}) {
    q4t::io::Json request;
    Q4T_CHECK(q4t::io::ParseJson(
                  std::string(R"({"messages":[{"role":"user","content":"q"}],)"
                              R"("tool_choice":")") +
                      choice + "\"}",
                  &request)
                  .ok());
    Q4T_CHECK(q4t::server::ValidateChatContract(request, "m", false).ok() ==
              (std::string(choice) != "required"));
  }
  return true;
}

Q4T_TEST(chat_capabilities_runtime_flags) {
  for (const bool media : {false, true}) {
    for (const bool mtp : {false, true}) {
      q4t::io::Json caps;
      Q4T_CHECK(q4t::io::ParseJson(
                    q4t::server::ChatCapabilitiesJson("m", media, mtp), &caps)
                    .ok());
      const auto* runtime = caps.Find("runtime");
      Q4T_CHECK(runtime && runtime->GetBool("media_enabled") == media);
      Q4T_CHECK(runtime->GetBool("mtp_enabled") == mtp);
      const auto* cancellation = caps.Find("cancellation");
      Q4T_CHECK(cancellation &&
                !cancellation->GetBool("acceptance_is_drained", true) &&
                !cancellation->GetBool("request_replay_idempotent", true));
    }
  }
  return true;
}

Q4T_TEST(chat_capabilities_model_escaping) {
  const std::string model = "test\"\\\nmodel";
  q4t::io::Json caps;
  Q4T_CHECK(q4t::io::ParseJson(
                q4t::server::ChatCapabilitiesJson(model, false, false), &caps)
                .ok());
  Q4T_CHECK(caps.GetString("model") == model);
  Q4T_CHECK(caps.GetArray("model_aliases") &&
            caps.GetArray("model_aliases")->array.empty());
  return true;
}

Q4T_TEST(chat_capabilities_reports_only_configured_chat_aliases) {
  using namespace q4t::server;
  std::vector<std::string> names = {"project/voice", "项目", "a\"b\\c"};
  ModelCatalog catalog;
  Q4T_CHECK(catalog.Configure("main", names, 0));
  const auto render = [&]() {
    return ChatCapabilitiesJson("main", false, true, 0, nullptr, true, true,
                                false, false, 64, false, false, true, true,
                                true, false, catalog.Aliases());
  };
  q4t::io::Json caps;
  Q4T_CHECK(q4t::io::ParseJson(render(), &caps));
  Q4T_CHECK(caps.GetString("model") == "main");
  const auto* aliases = caps.GetArray("model_aliases");
  Q4T_CHECK(aliases && aliases->array.size() == names.size());
  for (size_t i = 0; i < names.size(); ++i) {
    Q4T_CHECK(aliases->array[i].str == names[i]);
  }
  names.clear();
  for (int i = 0; i < 32; ++i) {
    names.push_back(std::string(255, '"') + static_cast<char>('A' + i));
  }
  Q4T_CHECK(catalog.Configure("main", names, 0));
  const auto full = render();
  Q4T_CHECK(full.size() > 65536 && full.size() <= 65536 + 32 * 515 + 32);
  Q4T_CHECK(q4t::io::ParseJson(full, &caps));
  aliases = caps.GetArray("model_aliases");
  Q4T_CHECK(aliases && aliases->array.size() == names.size());
  Q4T_CHECK(aliases->array.back().str == names.back());
  return true;
}

Q4T_TEST(chat_capabilities_media_and_host_failure_boundaries) {
  q4t::io::Json caps;
  Q4T_CHECK(q4t::io::ParseJson(
      q4t::server::ChatCapabilitiesJson("m", true, false), &caps));
  const auto* media = caps.Find("media_failures");
  const auto* health = caps.Find("model_health");
  Q4T_CHECK(health && health->GetString("profile") == "q4t-model-health-v1");
  Q4T_CHECK(health->GetString("error_code") == "model_unhealthy" &&
            health->GetBool("readiness_closed") &&
            health->GetBool("liveness_independent") &&
            !health->GetBool("automatic_recovery", true));
  Q4T_CHECK(media &&
            media->GetString("requested_load_failure") == "startup_rejected");
  Q4T_CHECK(media->GetInt("invalid_input_http_status") == 400 &&
            media->GetInt("device_failure_http_status") == 503 &&
            !media->GetBool("source_decode_hard_budget"));
  const auto* errors = caps.Find("errors");
  const auto* host = errors ? errors->Find("host_memory") : nullptr;
  Q4T_CHECK(host && host->GetInt("http_status") == 503 &&
            host->GetString("code") == "host_memory_exhausted" &&
            host->GetBool("fixed_buffer_fallback") &&
            !host->GetBool("recovery_guaranteed"));
  return true;
}

Q4T_TEST(chat_capabilities_native_completions_and_models) {
  q4t::io::Json caps;
  Q4T_CHECK(q4t::io::ParseJson(
      q4t::server::ChatCapabilitiesJson("m", false, true), &caps));
  const auto* completion = caps.Find("completions");
  Q4T_CHECK(completion &&
            completion->GetString("profile") == "q4t-completions-v1");
  Q4T_CHECK(completion->GetBool("usage_includes_unreturned_candidates"));
  Q4T_CHECK(completion->GetBool("prompt_logprobs"));
  Q4T_CHECK(completion->GetString("token_input") == "exact_ids");
  Q4T_CHECK(!completion->GetBool("best_of_selection_streaming", true));
  const auto* models = caps.Find("models");
  Q4T_CHECK(models && models->GetInt("loaded_base_delete") == 403);
  Q4T_CHECK(models->GetInt("max_aliases") == 32);
  return true;
}

Q4T_TEST(chat_capabilities_native_responses_state_and_recovery) {
  q4t::io::Json caps;
  Q4T_CHECK(q4t::io::ParseJson(
      q4t::server::ChatCapabilitiesJson("m", false, true), &caps));
  const auto* responses = caps.Find("responses");
  Q4T_CHECK(responses && responses->GetBool("shared_native_generation") &&
            responses->GetBool("store_default") &&
            !responses->GetBool("chat_done_sentinel", true));
  Q4T_CHECK(responses->GetString("beta_query_selector") == "beta=true");
  const auto* creation = responses->Find("creation_retry");
  Q4T_CHECK(creation &&
            creation->GetString("header") == "X-Stainless-Retry-Count" &&
            creation->GetString("positive_count") ==
                "stateless_foreground_only" &&
            creation->GetInt("status") == 409 &&
            creation->GetString("code") == "response_creation_outcome_unknown" &&
            !creation->GetBool("request_id_is_response_id", true) &&
            creation->GetArray("protected") &&
            creation->GetArray("protected")->array.size() == 8);
  const auto* receipt = responses->Find("creation_receipt");
  Q4T_CHECK(receipt && receipt->GetString("header") == "Idempotency-Key" &&
            receipt->GetBool("requires_store") &&
            receipt->GetString("lookup_field") == "q4t_replay_only" &&
            receipt->GetBool("lookup_value") &&
            receipt->GetInt("retention_seconds") == 86400 &&
            receipt->GetString("missing_receipt") ==
                "stored_write_outcome_unknown");
  const auto* agents = responses->Find("multi_agent");
  Q4T_CHECK(agents && agents->GetString("selector") == "responses_multi_agent=v1" &&
            agents->GetInt("default_max_concurrent_subagents") == 3 &&
            agents->GetBool("shared_output_budget") && agents->GetBool("agent_events") &&
            agents->GetArray("actions") && agents->GetArray("actions")->array.size() == 6);
  const auto* managed = caps.Find("agent_session_subagents");
  Q4T_CHECK(managed && managed->GetBool("turn_events") && managed->GetBool("session_memory") &&
            managed->GetArray("reads")->array.size() == 6 &&
            managed->GetArray("lifecycle")->array.size() == 4);
  Q4T_CHECK(responses->GetBool("previous_response_id") &&
            responses->GetBool("conversation"));
  const auto* identity = responses->Find("tool_identity");
  const auto* results = responses->Find("tool_results");
  Q4T_CHECK(identity && identity->GetBool("namespaces") &&
            identity->GetBool("public_call_namespace") &&
            identity->GetInt("max_expanded_tools") == 128);
  Q4T_CHECK(results && results->GetBool("output_schema") &&
            results->GetString("binding") == "invocation_time" &&
            results->GetBool("stored_and_queued") &&
            !results->GetBool("content_arrays_constrained", true) &&
            !results->GetBool("model_restart_on_error", true));
  const auto* summary = responses->Find("summary");
  const auto* moderation = responses->Find("moderation");
  Q4T_CHECK(moderation && moderation->GetBool("enabled") &&
            moderation->GetString("executor") == "native_served_model" &&
            moderation->GetBool("block_output_before_publication") &&
            moderation->GetBool("same_client_tpm") &&
            moderation->GetInt("max_steps") == 2 &&
            moderation->GetInt("auxiliary_output_tokens_per_step") == 512 &&
            !moderation->GetBool("model_restart_on_error", true));
  const auto* execution = responses->Find("reasoning_execution");
  Q4T_CHECK(execution &&
            execution->GetString("pro") == "native_deliberation_then_answer" &&
            execution->GetBool("effort_independent") &&
            execution->GetBool("shared_output_budget") &&
            !execution->GetBool("speculative_tool_execution", true) &&
            !execution->GetBool("cloud_model_equivalence", true));
  const auto* cache = responses->Find("prompt_cache");
  Q4T_CHECK(cache && cache->GetBool("native_state") &&
            cache->GetInt("max_writes") == 4 &&
            cache->GetInt("minimum_tokens") == 1024 &&
            !cache->GetBool("core_readiness_dependency", true));
  Q4T_CHECK(cache->GetString("prewarm") == "input_only_no_sampling");
  const auto* encrypted = responses->Find("encrypted_reasoning");
  Q4T_CHECK(encrypted && encrypted->GetBool("enabled") &&
            encrypted->GetString("algorithm") == "AES-256-GCM" &&
            encrypted->GetBool("key_persistence") &&
            encrypted->GetBool("rotation") &&
            encrypted->GetBool("store_false") &&
            encrypted->GetString("key_management") ==
                "native_cli_same_uid_unix_socket" &&
            !encrypted->GetBool("key_rotation_model_restart", true) &&
            !encrypted->GetBool("cross_provider_keys", true));
  Q4T_CHECK(responses->GetBool("reasoning_summary") && summary &&
            summary->GetBool("shared_output_budget") &&
            summary->GetBool("usage_includes_extra_input") &&
            summary->GetBool("single_request_admission") &&
            summary->GetBool("shared_cancellation") &&
            summary->GetString("source") == "actual_reasoning");
  const auto* compaction = responses->Find("compaction");
  Q4T_CHECK(compaction && compaction->GetBool("enabled") &&
            compaction->GetBool("automatic") &&
            compaction->GetBool("trigger_item") &&
            compaction->GetBool("shared_output_budget") &&
            compaction->GetBool("requires_measured_reduction") &&
            compaction->GetString("endpoint") == "/v1/responses/compact");
  const auto* truncation = responses->Find("truncation");
  Q4T_CHECK(truncation && truncation->GetBool("auto") &&
            truncation->GetBool("disabled") &&
            truncation->GetBool("preserves_active_turn") &&
            truncation->GetBool("persistent_history_unchanged"));
  const auto* jobs = responses->Find("background");
  Q4T_CHECK(jobs && jobs->GetInt("cancel_status") == 200 &&
            jobs->GetBool("cancel_idempotent") &&
            !jobs->GetBool("replays_started_generation", true) &&
            !jobs->GetBool("recovery_resets_deadline", true));
  Q4T_CHECK(jobs->GetString("recovery") == "verified_dead_owner_queued_only");
  const auto* conversations = caps.Find("conversations");
  Q4T_CHECK(conversations && conversations->GetBool("items_append") &&
            conversations->GetString("retention") == "until_explicit_delete");
  const auto* delete_retry = conversations->Find("delete_retry");
  const auto* deletes =
      delete_retry ? delete_retry->GetArray("operations") : nullptr;
  Q4T_CHECK(deletes && deletes->array.size() == 2 &&
            deletes->array[0].str == "delete" &&
            deletes->array[1].str == "item_delete");
  Q4T_CHECK(delete_retry->GetString("header") == "X-Stainless-Retry-Count" &&
            delete_retry->GetInt("positive_count_status") == 409 &&
            delete_retry->GetString("code") == "stored_write_outcome_unknown" &&
            !delete_retry->GetBool("automatic_retry", true));
  const auto* objects = caps.Find("application_state");
  Q4T_CHECK(objects && objects->GetBool("isolated_io") &&
            !objects->GetBool("core_readiness_dependency", true));
  const auto* stored_chat = caps.Find("stored_chat");
  const auto* history = stored_chat ? stored_chat->Find("history") : nullptr;
  Q4T_CHECK(history && history->GetString("header") == "X-Q4T-Chat-History" &&
            history->GetString("query") == "q4t_history_id" &&
            !history->GetBool("legacy_tagged", true) &&
            history->GetBool("create") && history->GetBool("keyed_replay") &&
            !history->GetBool("sse_header_confirms_commit", true) &&
            history->GetString("mismatch") == "stored_chat_history_changed" &&
            history->GetString("automatic_delete_retry") ==
                "stored_write_outcome_unknown");
  const auto* retry = objects->Find("stored_chat_creation_retry");
  Q4T_CHECK(retry && retry->GetString("header") == "X-Stainless-Retry-Count" &&
            retry->GetString("condition") ==
                "positive_count_and_store_true_without_key" &&
            retry->GetInt("status") == 409 &&
            retry->GetString("code") == "stored_chat_outcome_unknown" &&
            retry->GetBool("idempotency_key") &&
            retry->GetString("action") ==
                "retrieve_by_existing_identity_without_replay");
  const auto* chat_receipt = objects->Find("stored_chat_creation_receipt");
  Q4T_CHECK(chat_receipt &&
            chat_receipt->GetString("header") == "Idempotency-Key" &&
            chat_receipt->GetBool("requires_store") &&
            chat_receipt->GetString("lookup_field") == "q4t_replay_only" &&
            chat_receipt->GetBool("lookup_value") &&
            chat_receipt->GetBool("claim_before_preparation") &&
            chat_receipt->GetString("stream") == "reconstructed_deltas" &&
            chat_receipt->GetInt("retention_seconds") == 86400 &&
            chat_receipt->GetString("missing_receipt") ==
                "stored_write_outcome_unknown");
  const auto* sessions = caps.Find("agent_session_write_retry");
  Q4T_CHECK(sessions &&
            sessions->GetString("header") == "X-Stainless-Retry-Count" &&
            sessions->GetString("create") == "reject" &&
            sessions->GetString("update") == "reject" &&
            sessions->GetString("events") == "receipt_only" &&
            sessions->GetString("event_key") == "Idempotency-Key" &&
            sessions->GetString("cancel") == "original_target" &&
            sessions->GetString("delete") == "reject" &&
            sessions->GetString("artifact_delete") == "reject" &&
            sessions->GetString("missing_receipt") ==
                "stored_write_outcome_unknown");
  const auto* kit = caps.Find("chatkit");
  const auto* session_status = kit ? kit->Find("session_status") : nullptr;
  Q4T_CHECK(session_status && session_status->GetString("method") == "GET" &&
            session_status->GetString("path") ==
                "/v1/chatkit/sessions/{session_id}/status" &&
            session_status->GetInt("retention_after_expiry_seconds") == 86400 &&
            !session_status->GetBool("client_secret", true));
  const auto* browser = kit ? kit->Find("write_retry") : nullptr;
  Q4T_CHECK(browser && browser->GetBool("direct_upload") &&
            browser->GetString("header") == "X-Stainless-Retry-Count" &&
            browser->GetString("positive_count") ==
                "stored_write_outcome_unknown" &&
            browser->GetArray("except") &&
            browser->GetArray("except")->array.size() == 4);
  const auto* media = caps.Find("session_resource_retry");
  Q4T_CHECK(media && media->GetString("header") == "X-Stainless-Retry-Count");
  Q4T_CHECK(media->GetString("positive_count") ==
            "stored_write_outcome_unknown");
  for (auto key : {"chatkit_session_create", "chatkit_thread_delete",
                   "response_delete", "eval_and_run_delete",
                   "video_character_create", "voice_and_consent_writes",
                   "realtime_credentials", "realtime_trace_delete",
                   "live_and_realtime_call_controls"})
    Q4T_CHECK(media->GetBool(key));
  const auto* writes = caps.Find("application_write_retry");
  Q4T_CHECK(writes &&
            writes->GetString("header") == "X-Stainless-Retry-Count" &&
            writes->GetString("positive_count") == "reject" &&
            writes->GetString("code") == "stored_write_outcome_unknown" &&
            writes->GetArray("resources")->array.size() == 11 &&
            writes->GetArray("except")->array.at(0).str == "run_cancel");
  const auto* workspace = caps.Find("agent_workspace_write_retry");
  Q4T_CHECK(workspace &&
            workspace->GetString("header") == "X-Stainless-Retry-Count" &&
            workspace->GetString("prewarm") == "receipt_only" &&
            workspace->GetString("prewarm_key") == "Idempotency-Key" &&
            workspace->GetString("file_create") == "reject" &&
            workspace->GetString("missing_receipt") ==
                "stored_write_outcome_unknown");
  const auto* receipts = objects->Find("stored_write_receipts");
  const auto* batches = caps.Find("batches");
  const auto* create = batches ? batches->Find("creation_receipt") : nullptr;
  Q4T_CHECK(create && create->GetString("header") == "Idempotency-Key" &&
            create->GetString("lookup_field") == "q4t_replay_only" &&
            create->GetBool("lookup_value") &&
            create->GetString("match") == "same_client_key_target_and_body" &&
            create->GetInt("retention_seconds") == 86400 &&
            create->GetString("replay") == "current_resource" &&
            create->GetString("missing_receipt") ==
                "stored_write_outcome_unknown");
  const auto* evals = caps.Find("evals");
  const auto* eval_writes = evals ? evals->Find("write_receipts") : nullptr;
  Q4T_CHECK(eval_writes &&
            eval_writes->GetString("header") == "Idempotency-Key" &&
            eval_writes->GetString("lookup_field") == "q4t_replay_only" &&
            eval_writes->GetBool("lookup_value") &&
            eval_writes->GetInt("retention_seconds") == 86400 &&
            eval_writes->GetString("replay") == "current_resource" &&
            eval_writes->GetString("missing_receipt") ==
                "stored_write_outcome_unknown");
  const auto* targets = eval_writes->GetArray("post_paths");
  Q4T_CHECK(targets && targets->array.size() == 3 &&
            targets->array[0].str == "/v1/evals" &&
            targets->array[1].str == "/v1/evals/{eval_id}" &&
            targets->array[2].str == "/v1/evals/{eval_id}/runs");
  Q4T_CHECK(receipts && receipts->GetString("header") == "Idempotency-Key" &&
            receipts->GetString("lookup_field") == "q4t_replay_only" &&
            receipts->GetBool("lookup_value") &&
            receipts->GetString("match") == "same_client_key_target_and_body" &&
            receipts->GetInt("retention_seconds") == 86400 &&
            receipts->GetString("missing_receipt") ==
                "stored_write_outcome_unknown");
  const auto* paths = receipts->GetArray("post_paths");
  Q4T_CHECK(paths && paths->array.size() == 4 &&
            paths->array[0].str == "/v1/conversations" &&
            paths->array[1].str == "/v1/conversations/{conversation_id}" &&
            paths->array[2].str ==
                "/v1/conversations/{conversation_id}/items" &&
            paths->array[3].str == "/v1/chat/completions/{completion_id}");
  const auto* retention = objects->Find("retention");
  Q4T_CHECK(retention && retention->GetBool("active_tasks_protected") &&
            retention->GetBool("references_protected") &&
            retention->GetBool("collect_requires_plan_sha256") &&
            retention->GetInt("max_batch") == 128 &&
            retention->GetString("permanent_items_default") == "retain");
  Q4T_CHECK(objects->GetString("controller_recovery") ==
                "single_owned_thread_bounded_backoff" &&
            objects->GetString("foreground_reconciliation") ==
                "reserved_metadata_after_executor_cleanup");
  const auto* http = caps.Find("http");
  Q4T_CHECK(http &&
            http->GetString("query_parameters") ==
                "route_specific_closed_contract" &&
            http->GetInt("client_cancel_inflight") == 1);
  return true;
}

Q4T_TEST(tts_capability_pins_the_actual_talker_and_codec_independently_of_health) {
  using namespace q4t::server;
  for (bool enabled : {false, true}) {
    q4t::io::Json value;
    Q4T_CHECK(q4t::io::ParseJson(ChatCapabilitiesJson(
        "chat", false, true, 0, nullptr, false, false, false, false, 64,
        false, false, enabled), &value));
    const auto* speech = value.Find("speech");
    Q4T_CHECK(speech && speech->GetBool("enabled") == enabled);
    Q4T_CHECK(speech->GetString("profile") == kNativeTtsProfile);
    Q4T_CHECK(speech->GetString("model") == kNativeTtsModel);
    Q4T_CHECK(speech->GetString("revision") == kNativeTtsRevision);
    Q4T_CHECK(speech->GetString("weight_sha256") == kNativeTtsWeightSha256);
    Q4T_CHECK(speech->GetString("codec_weight_sha256") ==
              kNativeTtsCodecWeightSha256);
    Q4T_CHECK(!speech->GetBool("core_health_dependency", true));
    Q4T_CHECK(value.Find("chat_audio_output")->GetBool("enabled") == enabled);
  }
  return true;
}

Q4T_TEST(tts_discovery_only_lists_speakers_the_configured_model_can_synthesize) {
  using namespace q4t::server;
  for (bool builtin : {false, true}) {
    for (bool base : {false, true}) {
      q4t::io::Json value;
      Q4T_CHECK(q4t::io::ParseJson(
          ChatCapabilitiesJson("chat", false, true, 0, nullptr, false, false,
                               false, false, 64, false, false, builtin, base),
          &value));
      const auto* speech = value.Find("speech");
      Q4T_CHECK(speech && speech->GetBool("enabled") == (builtin || base) &&
                speech->GetBool("registered_custom_voices") == base);
      const auto* voices = speech->GetArray("voices");
      Q4T_CHECK(voices && voices->array.size() == (builtin ? 9U : 0U));
      for (size_t i = 0; i < voices->array.size(); ++i) {
        const auto& voice = voices->array[i];
        const auto& [name, id] = q4t::audio::kTtsBuiltinVoices[i];
        Q4T_CHECK(voice.IsString() && voice.str == name &&
                  q4t::audio::TtsBuiltinVoiceId(voice.str) == id);
      }
    }
  }
  return true;
}

Q4T_TEST(tts_icl_capability_preserves_reference_and_legacy_recovery_contracts) {
  using namespace q4t::server;
  for (bool enabled : {false, true}) {
    q4t::io::Json value;
    Q4T_CHECK(q4t::io::ParseJson(
        ChatCapabilitiesJson("chat", false, true, 0, nullptr, false, false,
                             false, false, 64, false, false, false, enabled),
        &value));
    const auto* speech = value.Find("speech");
    Q4T_CHECK(speech && speech->GetBool("registered_custom_voices") == enabled);
    const auto* icl = speech->Find("registered_voice_conditioning");
    Q4T_CHECK(icl && icl->object.size() == 10);
    Q4T_CHECK(icl->GetString("profile") == "q4t-registered-voice-icl-v1" &&
              icl->GetString("reference_format") == "q4t.tts-reference.v1");
    Q4T_CHECK(icl->GetInt("reference_sample_rate") == 24000 &&
              icl->GetInt("max_reference_frames") == 750 &&
              icl->GetInt("code_groups") == 16 &&
              icl->GetInt("codebook_size") == 2048);
    Q4T_CHECK(icl->GetString("reference_transcript") == "literal_context" &&
              icl->GetString("input_usage") == "text_and_all_reference_codes");
    Q4T_CHECK(icl->GetString("legacy_records") == "speaker_embedding_only" &&
              icl->GetString("invalid_reference") == "reject_without_fallback");
    Q4T_CHECK(value.GetBool("implementation_only") &&
              !value.GetBool("release_attestation", true));
  }
  return true;
}
