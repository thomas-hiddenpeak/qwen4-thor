#include "q4t/server/http_request.h"
#include "q4t/server/application_routes.h"
#include "q4t/server/application_query.h"
#include "q4t/test.h"

#include <sys/socket.h>
#include <unistd.h>

#include <atomic>
#include <barrier>
#include <chrono>
#include <cstdio>
#include <limits>
#include <memory>
#include <string>
#include <thread>
#include <tuple>
#include <vector>

#include "q4t/server/file_input.h"
#include "q4t/server/live_worker.h"
#include "q4t/server/voice_request.h"
#include "q4t/server/request_json.h"
#include "q4t/server/request_limits.h"
#include "q4t/trace/sha256.h"

namespace {

bool Read(const std::string& wire, std::string* body,
          q4t::server::HttpRequestHeaders* headers = nullptr,
          std::string* target = nullptr, std::string_view prefix = {}) {
  int fd[2];
  if (socketpair(AF_UNIX, SOCK_STREAM, 0, fd) != 0) return false;
  // A separate writer also exercises partial reads and requests > socket buf.
  std::thread writer([&] {
    size_t offset = 0;
    while (offset < wire.size()) {
      const ssize_t n = send(fd[0], wire.data() + offset,
                             wire.size() - offset, MSG_NOSIGNAL);
      if (n <= 0) break;
      offset += static_cast<size_t>(n);
    }
    shutdown(fd[0], SHUT_WR);
  });
  std::string method, path;
  const bool ok = q4t::server::ReadHttpRequest(
      fd[1], &method, &path, body, 30000, nullptr, nullptr, headers, {}, {},
      nullptr, {}, nullptr, prefix);
  shutdown(fd[1], SHUT_RDWR);
  writer.join();
  close(fd[0]);
  close(fd[1]);
  if (ok && target) *target = std::move(path);
  return ok;
}

std::string FullMetadataQuery() {
  // Distinct four-byte Unicode keys, 64 characters each. Every value has
  // 512 four-byte characters. Percent-encode the field name as well.
  std::string key, value, query;
  for (int i = 0; i < 512; ++i) {
    value += "%F0%9F%8C%B1";
    if (i < 63) key += "%F0%9F%8C%B1";
  }
  for (char digit : std::string_view("0123456789ABCDEF")) {
    if (!query.empty()) query += '&';
    query += "%6D%65%74%61%64%61%74%61%5B%F0%9F%8C%8";
    query += digit;
    query += key + "%5D=" + value;
  }
  return query;
}

}  // namespace

Q4T_TEST(application_metadata_query_matches_the_full_utf8_filter_contract) {
  using namespace q4t::server;
  const auto raw = FullMetadataQuery();
  Q4T_CHECK(raw.size() + 1 == kEncodedMetadataFiltersBytes);
  const auto page = ParseMetadataFilterQuery(raw + "&limit=20");
  Q4T_CHECK(page.ok() && page.value.object.size() == 17 &&
            page.value.GetInt("limit") == 20);
  for (const auto& [key, value] : page.value.object) {
    if (key == "limit") continue;
    Q4T_CHECK(key.size() == 10 + 64 * 4 && value.str.size() == 512 * 4);
  }
  const auto lines = ParseMetadataFilterQuery("metadata%5Ba%09b%5D=x%0Ay%00");
  Q4T_CHECK(lines.ok() && lines.value.GetString("metadata[a\tb]") ==
                              std::string("x\ny\0", 4));
  Q4T_CHECK(!ParseMetadataFilterQuery(raw + "&metadata[extra]=x").ok());
  Q4T_CHECK(!ParseMetadataFilterQuery("metadata[a]=x&metadata%5Ba%5D=y").ok());
  Q4T_CHECK(!ParseMetadataFilterQuery("other%0Akey=value").ok());
  Q4T_CHECK(!ParseMetadataFilterQuery("order=asc%0A").ok());
  Q4T_CHECK(!ParseMetadataFilterQuery("metadata[a]=x\ny").ok());
  Q4T_CHECK(!ParseMetadataFilterQuery("metadata[a]=%FF").ok());
  Q4T_CHECK(!ParseMetadataFilterQuery("metadata[a]=x&other=" +
                                      std::string(8192, 'a')).ok());
  Q4T_CHECK(!ParseApplicationQuery(raw).ok());
  Q4T_CHECK(!ParseApplicationQuery("metadata[a]=line%0Abreak").ok());
  return true;
}

Q4T_TEST(http_metadata_query_budget_is_specific_to_collection_reads) {
  using namespace q4t::server;
  const auto query = "?" + FullMetadataQuery();
  const std::string end = " HTTP/1.1\r\nHost: local\r\n\r\n";
  std::string body, parsed;
  for (const auto* path : {"/v1/agents/sessions", "/v1/chat/completions",
                           "/v1/vaults", "/v1/vaults/vault_xyz/credentials"}) {
    const auto target = path + query;
    Q4T_CHECK(Read("GET " + target + end, &body, nullptr, &parsed));
    Q4T_CHECK(parsed == target && body.empty());
    Q4T_CHECK(Read("GET /site" + target + end, &body, nullptr, &parsed,
                   "/site"));
    Q4T_CHECK(parsed == "/site" + target && body.empty());
  }
  HttpRequestHeaders headers;
  for (const auto* start : {"POST /v1/agents/sessions",
                            "GET /v1/agents/sessions/agent_session_xyz",
                            "GET /v1/vaults/vault_xyz/credentials/cred_xyz",
                            "GET /v1/models"}) {
    Q4T_CHECK(!Read(start + query + end, &body, &headers));
    Q4T_CHECK(headers.failure == HttpReceiveFailure::kHeaderTooLarge);
  }
  const auto fields = " HTTP/1.1\r\nHost: local\r\nX-Note: " +
                      std::string(64 * 1024, 'a') + "\r\n\r\n";
  Q4T_CHECK(!Read("GET /v1/vaults" + query + fields, &body, &headers));
  Q4T_CHECK(headers.failure == HttpReceiveFailure::kHeaderTooLarge);
  Q4T_CHECK(!Read("GET /sites/v1/vaults" + query + end, &body, &headers,
                  nullptr, "/site"));
  Q4T_CHECK(headers.failure == HttpReceiveFailure::kHeaderTooLarge);
  return true;
}

Q4T_TEST(http_prefixed_header_rules_preserve_the_untrusted_wire_target) {
  using namespace q4t::server;
  HttpRequestHeaders headers;
  std::string body, target;
  const auto send = [&](const std::string& path, const std::string& extra) {
    return Read("POST " + path + " HTTP/1.1\r\nHost: local\r\n"
                "Idempotency-Key: operation\r\n" + extra +
                "Content-Length: 0\r\n\r\n",
                &body, &headers, &target, "/site");
  };
  for (const auto* path : {"/site/v1/batches", "/site/v1/evals",
                           "/site/v1/evals/eval_a/runs",
                           "/site/v1/conversations/conv_a/items",
                           "/site/v1/chat/completions",
                           "/site/v1/responses?beta=true", "/v1/batches"}) {
    Q4T_CHECK(send(path, "") && target == path);
    Q4T_CHECK(headers.stored_write_key == "operation" &&
              headers.agent_event_key.empty());
    Q4T_CHECK(!send(path, "Idempotency-Key: another\r\n"));
    Q4T_CHECK(headers.error_code == "invalid_idempotency_key");
  }
  for (const auto* path : {"/site/v1/agents/environments",
                           "/site/v1/agents/sessions/agent_session_a/events"}) {
    Q4T_CHECK(send(path, "") && target == path);
    Q4T_CHECK(headers.agent_event_key == "operation" &&
              headers.stored_write_key.empty());
  }
  for (const auto* path : {"/site2/v1/batches", "/site/site/v1/batches",
                           "/other/v1/batches", "/site/v1/batches/x/cancel"}) {
    Q4T_CHECK(send(path, "X-Forwarded-Prefix: /other\r\n") && target == path);
    Q4T_CHECK(headers.stored_write_key.empty() && headers.agent_event_key.empty());
  }
  Q4T_CHECK(send("/site/v1/vector_stores/vs_a/file_batches",
                 "X-Stainless-Lang: js\r\n"
                 "X-Stainless-Package-Version: 7.47.0\r\n"));
  Q4T_CHECK(headers.legacy_sdk_version == "7.47.0");
  return true;
}

Q4T_TEST(http_transcription_large_fixed_and_chunked_binary_bodies) {
  using namespace q4t::server;
  std::string payload(128 * 1024, 'x');
  payload[127] = '\0';
  payload.back() = static_cast<char>(0xff);
  for (const auto target : {"/v1/audio/transcriptions",
                            "/v1/audio/transcriptions?invalid=1"}) {
    Q4T_CHECK(IsTranscriptionTarget(target));
    const auto prefix = "POST " + std::string(target) +
                        " HTTP/1.1\r\nHost: local\r\n";
    std::string body;
    Q4T_CHECK(Read(prefix + "Content-Length: 131072\r\n\r\n" + payload,
                    &body));
    Q4T_CHECK(body == payload);
    Q4T_CHECK(Read(prefix + "Transfer-Encoding: chunked\r\n\r\n20000\r\n" +
                      payload + "\r\n0\r\n\r\n", &body));
    Q4T_CHECK(body == payload);
  }
  Q4T_CHECK(!IsTranscriptionTarget("/v1/audio/transcriptions-extra"));
  Q4T_CHECK(!IsTranscriptionTarget("/v1/audio/transcriptions/"));
  return true;
}

Q4T_TEST(http_stored_write_key_is_bounded_and_scoped_to_mutations) {
  using namespace q4t::server;
  HttpRequestHeaders headers;
  std::string body;
  const auto send = [&](const std::string& path, const std::string& field,
                        const std::string& method = "POST") {
    return Read(method + " " + path + " HTTP/1.1\r\nHost: local\r\n" +
                    field + "\r\nContent-Length: 0\r\n\r\n",
                &body, &headers);
  };
  const std::string name = "Idempotency-Key: ";
  const std::string key(255, 'x');
  for (auto path : {"/v1/chat/completions", "/v1/chat/completions/chatcmpl_a",
                    "/v1/evals", "/v1/evals/eval_a", "/v1/evals/eval_a/runs",
                    "/v1/batches", "/v1/batches?",
                    "/v1/files", "/v1/files?q4t_replay_only=true",
                    "/v1/uploads", "/v1/uploads/upload_a/parts",
                    "/v1/uploads/upload_a/parts?q4t_replay_only=true",
                    "/v1/conversations", "/v1/responses",
                    "/v1/responses?beta=true", "/v1/conversations/conv_a",
                    "/v1/conversations/conv_a/items?include[]=example"}) {
    Q4T_CHECK(send(path, name + key));
    Q4T_CHECK(headers.stored_write_key == key &&
              headers.agent_event_key.empty());
    for (const auto& value : std::vector<std::string>{
             "", "a b", "a,b", key + "x", "one\r\nIDEMPOTENCY-KEY: two"}) {
      Q4T_CHECK(!send(path, name + value));
      Q4T_CHECK(headers.error_code == "invalid_idempotency_key");
    }
    Q4T_CHECK(!send(path, name + "a\r\nConnection: Idempotency-Key"));
    Q4T_CHECK(!send(path, "Trailer: Idempotency-Key"));
  }
  for (auto path :
       {"/v1/chat/completions/a/messages", "/v1/responses/input_tokens",
        "/v1/evals/eval_a/runs/evalrun_b",
        "/v1/evals/eval_a/runs/evalrun_b/cancel",
        "/v1/batches/batch_a", "/v1/batches/batch_a/cancel",
        "/v1/files/file_a", "/v1/uploads/upload_a/complete",
        "/v1/uploads/upload_a/cancel", "/v1/uploads/a/b/parts",
        "/v1/responses/resp_a/cancel", "/v1/responses/compact",
        "/v1/conversations/c/items/x", "/v1/chat/preflight"}) {
    Q4T_CHECK(send(path, name + key));
    Q4T_CHECK(headers.stored_write_key.empty());
  }
  Q4T_CHECK(send("/v1/conversations/c", name + key, "GET"));
  Q4T_CHECK(headers.stored_write_key.empty());
  return true;
}

Q4T_TEST(http_stored_chat_delete_preserves_only_unambiguous_retry_counts) {
  using namespace q4t::server;
  const std::string start =
      "DELETE /v1/chat/completions/chatcmpl_test HTTP/1.1\r\nHost: local\r\n";
  const std::string name = "X-Stainless-Retry-Count: ";
  HttpRequestHeaders headers;
  std::string body;
  for (const auto count : {0u, 1u, 2u, 4294967295u}) {
    Q4T_CHECK(Read(start + name + std::to_string(count) + "\r\n\r\n", &body,
                   &headers));
    Q4T_CHECK(headers.sdk_retry_count == count && body.empty());
  }
  Q4T_CHECK(Read(start + "\r\n", &body, &headers));
  Q4T_CHECK(headers.sdk_retry_count == 0);
  for (auto value : {"", "-1", "+1", "0, 1", "1x", "4294967296",
                     "0\r\nx-stainless-retry-count: 1"}) {
    Q4T_CHECK(!Read(start + name + value + "\r\n\r\n", &body, &headers));
    Q4T_CHECK(headers.error_code == "invalid_sdk_retry_count");
  }
  Q4T_CHECK(!Read(start + "Connection: x-stainless-retry-count\r\n" +
                      name + "1\r\n\r\n", &body));
  for (auto other : {"GET /v1/chat/completions/chatcmpl_test",
                     "GET /v1/files/file_test"}) {
    Q4T_CHECK(Read(std::string(other) + " HTTP/1.1\r\nHost: local\r\n" +
                       name + "1\r\n\r\n",
                   &body, &headers));
    Q4T_CHECK(headers.sdk_retry_count == 0);
  }
  return true;
}

Q4T_TEST(http_stateful_delete_retries_preserve_counts_for_mutable_targets) {
  using namespace q4t::server;
  HttpRequestHeaders headers;
  std::string body;
  for (auto path : {"/v1/conversations/conv_a",
                    "/v1/conversations/conv_a/items/msg_a",
                    "/v1/agents/sessions/agent_session_a",
                    "/v1/agents/sessions/agent_session_a/artifacts/artifact_b"}) {
    const auto start =
        std::string("DELETE ") + path + " HTTP/1.1\r\nHost: local\r\n";
    const std::string name = "X-Stainless-Retry-Count: ";
    for (unsigned count : {0u, 1u, 2u, 4294967295u}) {
      Q4T_CHECK(Read(start + name + std::to_string(count) + "\r\n\r\n", &body,
                     &headers));
      Q4T_CHECK(headers.sdk_retry_count == count && body.empty());
    }
    Q4T_CHECK(Read(start + "\r\n", &body, &headers));
    Q4T_CHECK(headers.sdk_retry_count == 0);
    for (auto bad : {"", "-1", "4294967296", "1.0", "1, 0",
                     "0\r\nx-stainless-retry-count: 1"}) {
      Q4T_CHECK(!Read(start + name + bad + "\r\n\r\n", &body, &headers));
      Q4T_CHECK(headers.error_code == "invalid_sdk_retry_count");
    }
    Q4T_CHECK(!Read(
        start + "Connection: x-stainless-retry-count\r\n" + name + "1\r\n\r\n",
        &body));
    Q4T_CHECK(Read(std::string("GET ") + path + " HTTP/1.1\r\nHost: local\r\n" +
                       name + "1\r\n\r\n",
                   &body, &headers));
    Q4T_CHECK(headers.sdk_retry_count == 0);
  }
  return true;
}

Q4T_TEST(http_application_retries_match_only_the_selected_mutations) {
  using namespace q4t::server;
  for (auto path : {"/v1/agents", "/v1/agents/agent_x",
                    "/v1/agents/automations/automation_x/invocations",
                    "/v1/agents/automations/automation_x/pause",
                    "/v1/agents/automations/automation_x/resume",
                    "/v1/agents/environments/templates/environment_template_a",
                    "/v1/prompts/pmpt_a/versions",
                    "/v1/vaults/vault_x/credentials/cred_a",
                    "/v1/webhook_endpoints/whe_a/rotate_secret",
                    "/v1/webhook_endpoints/whe_a/test", "/v1/assistants",
                    "/v1/threads/runs", "/v1/threads/thread_x/messages",
                    "/v1/threads/thread_x/runs/run_a/submit_tool_outputs"}) {
    Q4T_CHECK(IsUnreceiptedApplicationWrite("POST", path));
    Q4T_CHECK(!IsUnreceiptedApplicationWrite("GET", path));
    Q4T_CHECK(!IsUnreceiptedApplicationWrite("PUT", path));
  }
  for (auto path : {"/v1/agents/sessions", "/v1/agents/environments",
                    "/v1/agents/sessions/agent_session_a/events",
                    "/v1/threads/thread_x/runs/run_a/cancel",
                    "/v1/threads/thread_x/runs/run_a/steps",
                    "/v1/agents/automations/automation_x/invocations/invocation_x",
                    "/v1/responses", "/v1/requests/cancel", "/v1/evals",
                    "/v1/chat/completions", "/v1/webhook_event_types"}) {
    Q4T_CHECK(!IsUnreceiptedApplicationWrite("POST", path));
    Q4T_CHECK(!IsUnreceiptedApplicationWrite("DELETE", path));
  }
  HttpRequestHeaders headers;
  std::string body;
  for (auto path : {"/v1/vaults/vault_a", "/v1/vaults/vault_a/credentials/cred_a",
                    "/v1/agents/agent_a", "/v1/agents/automations/automation_a",
                    "/v1/agents/environments/templates/environment_template_a",
                    "/v1/assistants/asst_a", "/v1/threads/thread_x",
                    "/v1/threads/thread_a/messages/msg_a",
                    "/v1/webhook_endpoints/whe_a", "/v1/prompts/pmpt_a"}) {
    Q4T_CHECK(IsUnreceiptedApplicationWrite("DELETE", path));
    const auto start =
        std::string("DELETE ") + path + " HTTP/1.1\r\nHost: local\r\n";
    const std::string count = "X-Stainless-Retry-Count: 2\r\n";
    Q4T_CHECK(Read(start + count + "\r\n", &body, &headers));
    Q4T_CHECK(headers.sdk_retry_count == 2 && body.empty());
    Q4T_CHECK(!Read(start + count + count + "\r\n", &body, &headers));
    Q4T_CHECK(headers.error_code == "invalid_sdk_retry_count");
    Q4T_CHECK(Read(start + "\r\n", &body, &headers));
    Q4T_CHECK(headers.sdk_retry_count == 0);
  }
  return true;
}

Q4T_TEST(http_vector_writes_preserve_retry_count_on_mutations_only) {
  using namespace q4t::server;
  for (auto path : {"/v1/vector_stores", "/v1/vector_stores/vs_a",
                    "/v1/vector_stores/vs_a/files",
                    "/v1/vector_stores/vs_a/files/file_a",
                    "/v1/vector_stores/vs_a/file_batches"}) {
    Q4T_CHECK(IsVectorStoreWrite("POST", path));
    Q4T_CHECK(!IsVectorStoreWrite("GET", path));
  }
  for (auto path : {"/v1/vector_stores/vs_a/search",
                    "/v1/vector_stores/vs_a/files/file_a/content",
                    "/v1/vector_stores/vs_a/file_batches/b_a/cancel",
                    "/v1/vector_stores/vs_a/file_batches/b_a/files",
                    "/v1/vector_stores/vs_a//files", "/v1/files/file_a"}) {
    Q4T_CHECK(!IsVectorStoreWrite("POST", path));
    Q4T_CHECK(!IsVectorStoreWrite("DELETE", path));
  }
  Q4T_CHECK(!IsVectorStoreWrite("DELETE", "/v1/vector_stores/vs_a/files"));
  HttpRequestHeaders headers;
  std::string body;
  for (auto path : {"/v1/vector_stores/vs_a",
                    "/v1/vector_stores/vs_a/files/file_a"}) {
    Q4T_CHECK(IsVectorStoreWrite("DELETE", path));
    const auto start =
        std::string("DELETE ") + path + " HTTP/1.1\r\nHost: local\r\n";
    const std::string count = "X-Stainless-Retry-Count: 1\r\n";
    Q4T_CHECK(Read(start + count + "\r\n", &body, &headers));
    Q4T_CHECK(headers.sdk_retry_count == 1);
    Q4T_CHECK(!Read(start + count + count + "\r\n", &body, &headers));
    Q4T_CHECK(headers.error_code == "invalid_sdk_retry_count");
    Q4T_CHECK(Read(start + "\r\n", &body, &headers));
    Q4T_CHECK(headers.sdk_retry_count == 0);
  }
  return true;
}

Q4T_TEST(http_chatkit_session_cache_policy_precedes_header_validation) {
  q4t::server::HttpRequestHeaders headers;
  std::string body;
  const std::string end = " HTTP/1.1\r\nHost: test\r\n";
  for (const std::string path : {"/v1/chatkit/sessions",
                                 "/v1/chatkit/sessions/cksess_a/cancel",
                                 "/v1/chatkit/sessions/cksess_b/status"}) {
    const auto line = "GET " + path + end;
    Q4T_CHECK(Read(line + "\r\n", &body, &headers));
    Q4T_CHECK(headers.response_no_store);
    Q4T_CHECK(Read("GET /site" + path + "?x=1" + end + "\r\n", &body,
                   &headers, nullptr, "/site"));
    Q4T_CHECK(headers.response_no_store);
    Q4T_CHECK(!Read(line + "Host: second\r\n\r\n", &body, &headers));
    Q4T_CHECK(headers.response_no_store);
    Q4T_CHECK(Read("GET /v1/models" + end + "\r\n", &body, &headers));
    Q4T_CHECK(!headers.response_no_store);
  }
  Q4T_CHECK(Read("GET /v1/chatkit/threads" + end +
                     "OpenAI-Beta: chatkit_beta=v1\r\n\r\n",
                 &body, &headers));
  Q4T_CHECK(!headers.response_no_store);
  return true;
}

Q4T_TEST(http_session_resource_retry_is_bound_to_method_and_route) {
  using namespace q4t::server;
  auto guarded = [](std::string_view method, std::string_view path) {
    return IsUnreceiptedMediaWrite(method, path) ||
           IsUnreceiptedApplicationWrite(method, path);
  };
  for (auto path : {
           "/v1/videos/characters",
           "/v1/chatkit/sessions",
           "/v1/audio/voice_consents",
           "/v1/audio/voice_consents/cons_a",
           "/v1/audio/voices",
           "/v1/live/sessions",
           "/v1/live/sessions/live_a/reject",
           "/v1/live/sessions/live_a/accept",
           "/v1/live/sessions/live_a/hangup",
           "/v1/realtime/calls/rtc_a/hangup",
           "/v1/realtime/client_secrets",
           "/v1/realtime/translations/client_secrets",
           "/v1/realtime/transcription_sessions",
           "/v1/realtime/sessions",
           "/v1/realtime/calls",
           "/v1/realtime/translations/calls",
           "/v1/realtime/calls/rtc_a/accept",
           "/v1/live/sessions/live_a/refer",
           "/v1/realtime/calls/rtc_a/refer",
           "/v1/realtime/calls/rtc_a/reject",
           "/v1/live/sessions/live_a/fork"}) {
    Q4T_CHECK(guarded("POST", path));
    Q4T_CHECK(!guarded("GET", path));
  }
  HttpRequestHeaders headers;
  std::string body;
  for (auto path : {
           "/v1/evals/eval_one",
           "/v1/evals/eval_one/runs/evalrun_a",
           "/v1/chatkit/threads/cthr_a",
           "/v1/responses/resp_a",
           "/v1/audio/voice_consents/cons_a",
           "/v1/audio/voices/voice_a",
           "/v1/realtime/traces/trace_a"}) {
    Q4T_CHECK(guarded("DELETE", path));
    Q4T_CHECK(!guarded("GET", path));
    const auto start =
        std::string("DELETE ") + path + " HTTP/1.1\r\nHost: local\r\n";
    const std::string count = "X-Stainless-Retry-Count: 2\r\n";
    Q4T_CHECK(Read(start + count + "\r\n", &body, &headers));
    Q4T_CHECK(headers.sdk_retry_count == 2);
    Q4T_CHECK(!Read(start + count + count + "\r\n", &body, &headers));
    Q4T_CHECK(headers.error_code == "invalid_sdk_retry_count");
    Q4T_CHECK(Read(start + "\r\n", &body, &headers));
    Q4T_CHECK(headers.sdk_retry_count == 0);
  }
  Q4T_CHECK(guarded("DELETE", "/v1/responses/resp_a?beta=true"));
  for (auto path : {"/v1/chatkit/sessions/cksess_a/cancel",
                    "/v1/chatkit", "/v1/chatkit/attachments",
                    "/v1/evals/eval_one/runs/evalrun_a/cancel",
                    "/v1/responses/resp_a/cancel", "/v1/responses/compact",
                    "/v1/audio/speech", "/v1/audio/transcriptions",
                    "/v1/live/sessions/live_/fork",
                    "/v1/realtime/calls/rtc_/accept"}) {
    Q4T_CHECK(!guarded("POST", path));
    Q4T_CHECK(!guarded("DELETE", path));
  }
  Q4T_CHECK(!guarded("POST", "/v1/evals/eval_one/runs/evalrun_a"));
  return true;
}

Q4T_TEST(http_file_resource_retry_count_is_scoped_before_streaming) {
  using namespace q4t::server;
  for (auto path : {"/v1/skills", "/v1/skills/skill_a",
                    "/v1/skills/skill_a/versions", "/v1/containers",
                    "/v1/containers/cntr_a/files"}) {
    Q4T_CHECK(IsUnreceiptedFileWrite("POST", path));
    Q4T_CHECK(!IsUnreceiptedFileWrite("GET", path));
  }
  for (auto path : {"/v1/skills/skill_a/versions/1/content",
                    "/v1/containers/cntr_a/files/cfile_x/content",
                    "/v1/skills/skill_/versions", "/v1/containers/cntr_",
                    "/v1/containers/cntr_a/files/bad", "/v1/files",
                    "/v1/uploads/upload_a/parts", "/v1/uploads/upload_a/cancel",
                    "/v1/uploads/upload_a/complete"}) {
    Q4T_CHECK(!IsUnreceiptedFileWrite("POST", path));
    Q4T_CHECK(!IsUnreceiptedFileWrite("DELETE", path));
  }
  HttpRequestHeaders headers;
  std::string body;
  for (auto path : {"/v1/skills/skill_a", "/v1/skills/skill_a/versions/1",
                    "/v1/containers/cntr_a",
                    "/v1/containers/cntr_a/files/cfile_a", "/v1/files/file_x"}) {
    Q4T_CHECK(IsUnreceiptedFileWrite("DELETE", path));
    const auto start =
        std::string("DELETE ") + path + " HTTP/1.1\r\nHost: local\r\n";
    const std::string count = "X-Stainless-Retry-Count: 1\r\n";
    Q4T_CHECK(Read(start + count + "\r\n", &body, &headers));
    Q4T_CHECK(headers.sdk_retry_count == 1 && body.empty());
    Q4T_CHECK(!Read(start + count + count + "\r\n", &body, &headers));
    Q4T_CHECK(headers.error_code == "invalid_sdk_retry_count");
    Q4T_CHECK(Read(start + "\r\n", &body, &headers));
    Q4T_CHECK(headers.sdk_retry_count == 0);
  }
  return true;
}

Q4T_TEST(http_stored_write_retry_count_is_unambiguous_and_request_local) {
  using namespace q4t::server;
  const std::string start = "POST /v1/conversations/conv_x/items HTTP/1.1\r\n"
                            "Host: local\r\nContent-Type: application/json\r\n";
  const std::string end = "Content-Length: 2\r\n\r\n{}";
  const std::string name = "X-Stainless-Retry-Count: ";
  HttpRequestHeaders headers;
  std::string body;
  for (const auto count : {0u, 1u, 2u, 4294967295u}) {
    Q4T_CHECK(Read(start + name + std::to_string(count) + "\r\n" + end,
                   &body, &headers));
    Q4T_CHECK(headers.sdk_retry_count == count && body == "{}");
  }
  Q4T_CHECK(Read(start + end, &body, &headers));
  Q4T_CHECK(headers.sdk_retry_count == 0);
  const std::string create = "POST /v1/chat/completions HTTP/1.1\r\n"
                             "Host: local\r\nContent-Type: application/json\r\n";
  Q4T_CHECK(Read(create + name + "1\r\n" + end, &body, &headers));
  Q4T_CHECK(headers.sdk_retry_count == 1);
  Q4T_CHECK(Read(create + end, &body, &headers));
  Q4T_CHECK(headers.sdk_retry_count == 0);
  for (auto value : {"", "-1", "+1", "0, 1", "2x", "4294967296",
                     "0\r\nx-stainless-retry-count: 1"}) {
    Q4T_CHECK(!Read(start + name + value + "\r\n" + end, &body, &headers));
    Q4T_CHECK(headers.error_code == "invalid_sdk_retry_count");
  }
  Q4T_CHECK(!Read(start + "Connection: x-stainless-retry-count\r\n" +
                      name + "1\r\n" + end, &body));
  Q4T_CHECK(!Read(start + "Transfer-Encoding: chunked\r\n"
                          "Trailer: X-Stainless-Retry-Count\r\n\r\n"
                          "2\r\n{}\r\n0\r\n" +
                      name + "1\r\n\r\n", &body));
  Q4T_CHECK(!Read(start + "Transfer-Encoding: chunked\r\n\r\n"
                          "2\r\n{}\r\n0\r\n" +
                      name + "1\r\n\r\n", &body));
  return true;
}

Q4T_TEST(http_responses_presentation_matches_published_sdk_ranges) {
  const std::string lang = "X-Stainless-Lang: python\r\n";
  const std::string version = "X-Stainless-Package-Version: ";
  const std::string old = version + "2.8.1\r\n";
  q4t::server::HttpRequestHeaders parsed;
  std::string body;
  for (const auto& [headers, expected] :
       std::vector<std::pair<std::string, std::string>>{
           {lang + version + "2.8.0\r\n", "2.8.0"},
           {old + lang, "2.8.1"},
           {lang + version + "2.32.0\r\n", "2.32.0"},
           {lang + version + "1.79.0\r\n", ""},
           {lang + version + "1.80.0\r\n", "1.80.0"},
           {lang + version + "2.7.2\r\n", "2.7.2"},
           {lang + version + "2.33.0\r\n", "2.33.0"},
           {lang + version + "3.0.2\r\n", "3.0.2"},
           {lang + version + "3.1.0\r\n", "3.1.0"},
           {lang + version + "3.8.1\r\n", "3.8.1"},
           {lang + version + "3.9.0\r\n", ""},
           {lang + version + "2.8.1rc1\r\n", ""},
           {lang + version + "2.08.1\r\n", ""},
           {lang + version + "2.8.\r\n", ""},
           {"X-Stainless-Lang: js\r\n" + old, ""},
           {old, ""}, {lang + old + old, ""}, {lang + old + lang, ""},
           {lang + old + "Connection: x-stainless-package-version\r\n", ""},
           {lang + old + "Connection: x-stainless-lang\r\n", ""}}) {
    Q4T_CHECK(Read("GET /v1/responses/resp_example HTTP/1.1\r\nHost: test\r\n" +
                       headers + "\r\n", &body, &parsed));
    Q4T_CHECK(parsed.legacy_sdk_version == expected);
    Q4T_CHECK(!parsed.ResponsesProfile().stream_output_text);
  }
  return true;
}

Q4T_TEST(http_javascript_responses_version_selects_declared_wire_types) {
  using namespace q4t::server;
  using View = ResponsesSdkView;
  const std::string lang = "X-Stainless-Lang: js\r\n";
  const std::string header = "X-Stainless-Package-Version: ";
  const auto read = [&](const std::string& fields, HttpRequestHeaders* result) {
    std::string body;
    return Read("GET /v1/responses/r HTTP/1.1\r\nHost: test\r\n" +
                    fields + "\r\n", &body, result);
  };
  for (const auto& [version, view, aggregate] :
       std::vector<std::tuple<std::string, View, bool>>{
           {"4.86.2", View::kCurrent, false},
           {"4.87.0", View::kCurrent, true},
           {"4.100.0", View::kCurrent, true},
           {"4.101.0", View::kStringMcpError, true},
           {"5.23.2", View::kStringMcpError, true},
           {"6.0.0", View::kStringMcpErrorAndNamedArguments, true},
           {"6.8.1", View::kStringMcpErrorAndNamedArguments, true},
           {"6.9.0", View::kStringMcpErrorAndHyphenatedCache, true},
           {"6.34.0", View::kStringMcpErrorAndHyphenatedCache, true},
           {"6.35.0", View::kStringMcpErrorAndNamedArguments, true},
           {"6.44.0", View::kStringMcpErrorAndNamedArguments, true},
           {"6.45.0", View::kStringMcpErrorAndNamedArguments, false},
           {"7.4.0", View::kStringMcpErrorAndNamedArguments, false},
           {"7.5.0", View::kNamedArguments, false},
           {"7.10.0", View::kNamedArguments, false},
           {"7.11.0", View::kCurrent, false},
           {"7.47.0", View::kCurrent, false},
           {"7.010.0", View::kCurrent, false},
           {"6.8.1-rc.1", View::kCurrent, false}}) {
    HttpRequestHeaders parsed;
    Q4T_CHECK(read(header + version + "\r\n" + lang, &parsed));
    Q4T_CHECK(parsed.ResponsesView() == view);
    Q4T_CHECK(parsed.ResponsesProfile().stream_output_text == aggregate);
    const bool forward = view != View::kCurrent || aggregate;
    Q4T_CHECK(parsed.legacy_sdk_version == (forward ? version : ""));
    Q4T_CHECK((parsed.sdk_language == ResponsesSdkLanguage::kJavaScript) ==
              forward);
  }
  const std::string version = header + "7.10.0\r\n";
  for (const auto& fields :
       {lang + lang + version, lang + version + version,
        lang + "X-Stainless-Lang: python\r\n" + version,
        lang + version + "Connection: x-stainless-lang\r\n",
        lang + version + "Connection: x-stainless-package-version\r\n",
        std::string("X-Stainless-Lang: unknown\r\n") + version}) {
    HttpRequestHeaders parsed;
    Q4T_CHECK(read(fields, &parsed));
    Q4T_CHECK(parsed.ResponsesView() == View::kCurrent);
    Q4T_CHECK(parsed.legacy_sdk_version.empty());
  }
  return true;
}

Q4T_TEST(http_beta_header_matches_complete_case_sensitive_selection) {
  using namespace q4t::server;
  for (const auto& [header, responses, agents] :
       std::vector<std::tuple<std::string, bool, bool>>{
           {"openai-beta: responses_multi_agent=v1\r\n", true, false},
           {"OpenAI-Beta: a=v1,\tresponses_multi_agent=v1 ,b=v2\r\n", true, false},
           {"OpenAI-Beta: responses_multi_agent=v10\r\n", false, false},
           {"OpenAI-Beta: RESPONSES_MULTI_AGENT=v1\r\n", false, false},
           {"OpenAI-Beta: agents=v1\r\n", false, true},
           {"OpenAI-Beta: agents=v1, responses_multi_agent=v1\r\n", true, true},
           {"OpenAI-Beta: agents=v10\r\n", false, false},
           {"", false, false}}) {
    int fd[2];
    Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
    const auto wire = "GET /v1/responses/r?beta=true HTTP/1.1\r\nHost: h\r\n" +
                      header + "\r\n";
    Q4T_CHECK(write(fd[0], wire.data(), wire.size()) == ssize_t(wire.size()));
    std::string method, path, body;
    HttpRequestHeaders headers;
    int status = 0;
    const bool ok = ReadHttpRequest(fd[1], &method, &path, &body, 500, nullptr,
                                    &status, &headers);
    close(fd[0]);
    close(fd[1]);
    Q4T_CHECK(ok && headers.responses_multi_agent == responses &&
              headers.agents_beta == agents);
  }
  return true;
}

Q4T_TEST(http_transcription_limits_reject_before_body_read) {
  using namespace q4t::server;
  struct Case {
    const char* path;
    const char* frame;
    size_t admitted_limit;
    int status;
    size_t occupied;
  };
  const Case cases[] = {
      {"/v1/audio/transcriptions", "Content-Length: 33554433\r\n\r\n",
       kChatBodyBytes, 413, 0},
      {"/v1/audio/transcriptions", "Content-Length: 8193\r\n\r\n",
       8192, 413, 0},
      {"/v1/audio/transcriptions", "Transfer-Encoding: chunked\r\n\r\n"
                                     "2000001\r\n",
       kChatBodyBytes, 413, 0},
      {"/v1/audio/transcriptions", "Transfer-Encoding: chunked\r\n\r\n"
                                     "2001\r\n",
       8192, 413, 0},
      {"/v1/audio/transcriptions-extra", "Content-Length: 4097\r\n\r\n",
       kChatBodyBytes, 413, 0},
      {"/v1/audio/transcriptions", "Content-Length: 8192\r\n\r\n",
       kChatBodyBytes, 503, 1}};
  for (const auto& c : cases) {
    int fd[2];
    Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
    const auto wire = "POST " + std::string(c.path) +
                      " HTTP/1.1\r\nHost: local\r\n" + c.frame;
    Q4T_CHECK(send(fd[0], wire.data(), wire.size(), MSG_NOSIGNAL) ==
                static_cast<ssize_t>(wire.size()));
    HttpBodyBudget budget(8192);
    HttpBodyLease occupied(budget), lease(budget);
    if (c.occupied) Q4T_CHECK(occupied.Acquire(c.occupied));
    HttpRequestHeaders headers;
    std::string method, target, body;
    int status = 0;
    const bool ok = ReadHttpRequest(
        fd[1], &method, &target, &body, 500, &lease, &status, &headers, [&] {
          headers.body_limit = c.admitted_limit;
          return true;
        });
    close(fd[0]);
    close(fd[1]);
    Q4T_CHECK(!ok && status == c.status && body.empty());
    Q4T_CHECK(budget.Used() == c.occupied);
    Q4T_CHECK(headers.failure ==
                (c.status == 413 ? HttpReceiveFailure::kBodyTooLarge
                                 : HttpReceiveFailure::kBodyCapacity));
  }
  return true;
}

Q4T_TEST(http_conversation_routes_are_scoped_business_operations) {
  using namespace q4t::server;
  for (const auto path : {"/v1/conversations", "/v1/conversations/conv_1",
                          "/v1/conversations/conv_1/items",
                          "/v1/conversations/conv_1/items/item_1"}) {
    for (const auto method : {"GET", "POST", "DELETE"}) {
      Q4T_CHECK(ClassifyHttpConnection(method, path) ==
                HttpConnectionClass::kBusiness);
      const bool allowed = std::string_view(path) == "/v1/conversations"
                               ? std::string_view(method) == "POST"
                           : std::string_view(path).ends_with("/items")
                               ? std::string_view(method) != "DELETE"
                           : std::string_view(path).ends_with("/item_1")
                               ? std::string_view(method) != "POST"
                               : true;
      Q4T_CHECK(ConversationMethodAllowed(method, path) == allowed);
      Q4T_CHECK(
          ConversationMethodAllowed(
              method, std::string(path) +
                          "?include%5B%5D=message.output_text.logprobs") ==
          allowed);
    }
  }
  for (const auto path : {"/v1/conversations/", "/v1/conversationsx",
                          "/v1/conversations/../items", "/v1/conversations/a#b",
                          "/v1/conversations/a/items/", "/v1/conversations/a/b",
                          "/v1/conversations/a/items/b/c"})
    Q4T_CHECK(!ConversationMethodAllowed("GET", path));
  return true;
}

Q4T_TEST(agent_registration_metadata_and_writes_use_separate_lanes) {
  using namespace q4t::server;
  for (const auto* path : {"/v1/agents", "/v1/agents/agent_x"}) {
    Q4T_CHECK(ClassifyHttpConnection("GET", path) ==
              HttpConnectionClass::kObservation);
    Q4T_CHECK(ClassifyHttpConnection("POST", path) ==
              HttpConnectionClass::kBusiness);
  }
  Q4T_CHECK(ClassifyHttpConnection("DELETE", "/v1/agents/agent_x") ==
            HttpConnectionClass::kObservation);
  for (const auto* path : {"/v1/agents", "/v1/agents/agent_x"}) {
    const bool collection = std::string_view(path) == "/v1/agents";
    for (const auto method : {"GET", "POST", "DELETE"}) {
      Q4T_CHECK(!ConversationMethodAllowed(method, path));
      Q4T_CHECK(AgentRegistrationMethodAllowed(method, path) ==
                (!collection || std::string_view(method) != "DELETE"));
    }
  }
  for (const auto* path : {"/v1/agents/agent_", "/v1/agents/sessions",
                           "/v1/agents/agent_x/turns", "/v1/agents#x"})
    Q4T_CHECK(!IsAgentRegistrationTarget(path));
  return true;
}

Q4T_TEST(http_conversation_body_uses_shared_budget_before_reading) {
  using namespace q4t::server;
  for (const auto path : {"/v1/agents", "/v1/agents/agent_1",
                          "/v1/conversations", "/v1/conversations/conv_1",
                          "/v1/conversations/conv_1/items?include%5B%5D=x"}) {
    const auto prefix =
        "POST " + std::string(path) +
        " HTTP/1.1\r\nHost: local\r\nContent-Length: 8192\r\n\r\n";
    std::string body;
    Q4T_CHECK(Read(prefix + std::string(8192, 'x'), &body));
    Q4T_CHECK(body.size() == 8192);
    int fd[2];
    Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
    Q4T_CHECK(send(fd[0], prefix.data(), prefix.size(), MSG_NOSIGNAL) > 0);
    HttpBodyBudget budget(8192);
    HttpBodyLease occupied(budget), lease(budget);
    Q4T_CHECK(occupied.Acquire(1));
    HttpRequestHeaders headers;
    std::string method, target;
    int status = 0;
    const bool ok = ReadHttpRequest(fd[1], &method, &target, &body, 500, &lease,
                                    &status, &headers);
    close(fd[0]);
    close(fd[1]);
    Q4T_CHECK(!ok && status == 503 && budget.Used() == 1);
    Q4T_CHECK(headers.failure == HttpReceiveFailure::kBodyCapacity);
  }
  return true;
}

Q4T_TEST(http_stored_chat_routes_and_body_budget) {
  using namespace q4t::server;
  for (const auto path : {"/v1/chat/completions?metadata%5Btag%5D=x",
                          "/v1/chat/completions/chat_1",
                          "/v1/chat/completions/chat_1/messages?limit=1"}) {
    Q4T_CHECK(StoredChatMethodAllowed("GET", path));
    Q4T_CHECK(ClassifyHttpConnection("GET", path) == HttpConnectionClass::kObservation);
  }
  Q4T_CHECK(ClassifyHttpConnection("POST", "/v1/chat/completions") == HttpConnectionClass::kBusiness);
  Q4T_CHECK(ClassifyHttpConnection("POST", "/v1/chat/completions/chat_1") == HttpConnectionClass::kObservation);
  for (const auto path : {"/v1/chat/completions/", "/v1/chat/completions/../messages",
                          "/v1/chat/completions/a#b", "/v1/chat/completions/a/messages/b"})
    Q4T_CHECK(!StoredChatMethodAllowed("GET", path));
  const std::string prefix = "POST /v1/chat/completions/chat_1 HTTP/1.1\r\nHost: local\r\nContent-Length: 8192\r\n\r\n";
  std::string body;
  Q4T_CHECK(Read(prefix + std::string(8192, 'x'), &body));
  int fd[2]; Q4T_CHECK(!socketpair(AF_UNIX, SOCK_STREAM, 0, fd));
  Q4T_CHECK(send(fd[0], prefix.data(), prefix.size(), MSG_NOSIGNAL) > 0);
  HttpBodyBudget budget(8192); HttpBodyLease held(budget), incoming(budget);
  Q4T_CHECK(held.Acquire(1));
  HttpRequestHeaders headers; std::string method, path; int status = 0;
  const bool ok = ReadHttpRequest(fd[1], &method, &path, &body, 500, &incoming, &status, &headers);
  close(fd[0]); close(fd[1]);
  Q4T_CHECK(!ok && status == 503 && budget.Used() == 1 && headers.failure == HttpReceiveFailure::kBodyCapacity);
  return true;
}

Q4T_TEST(http_connection_classification_exact_route_and_method) {
  using namespace q4t::server;
  for (const auto path : {"/metrics", "/v1/config", "/v1/capabilities",
                           "/v1/models"}) {
    Q4T_CHECK(ClassifyHttpConnection("GET", path) ==
              HttpConnectionClass::kObservation);
    for (const auto method : {"POST", "HEAD", "get"})
      Q4T_CHECK(ClassifyHttpConnection(method, path) ==
                HttpConnectionClass::kBusiness);
    for (const auto suffix : {"?x=1", "/", "/anything"})
      Q4T_CHECK(ClassifyHttpConnection("GET", std::string(path) + suffix) ==
                (std::string_view(path) == "/v1/models" &&
                         std::string_view(suffix) != "?x=1"
                     ? HttpConnectionClass::kObservation
                     : HttpConnectionClass::kBusiness));
  }
  for (const auto path : {"/healthz", "/livez", "/readyz"})
    Q4T_CHECK(ClassifyHttpConnection("GET", path) ==
              HttpConnectionClass::kControl);
  Q4T_CHECK(ClassifyHttpConnection("POST", "/v1/requests/cancel") ==
            HttpConnectionClass::kControl);
  Q4T_CHECK(ClassifyHttpConnection("POST", "/v1/live/sessions") ==
            HttpConnectionClass::kRealtime);
  Q4T_CHECK(ClassifyHttpConnection("POST", "/v1/live/sessions?unknown=1") ==
            HttpConnectionClass::kBusiness);
  Q4T_CHECK(ClassifyHttpConnection("GET", "/v1/requests/cancel") ==
            HttpConnectionClass::kBusiness);
  Q4T_CHECK(ClassifyHttpConnection("POST", "/v1/completions") ==
            HttpConnectionClass::kBusiness);
  Q4T_CHECK(ClassifyHttpConnection("DELETE", "/v1/models/org%2Falias") ==
            HttpConnectionClass::kControl);
  return true;
}

Q4T_TEST(http_connection_atomic_limit_and_reuse) {
  using q4t::server::AcquireHttpConnection;
  std::atomic<int> count{0}, successes{0};
  std::barrier start(16), acquired(16);
  std::vector<std::thread> callers;
  for (int i = 0; i < 16; ++i) {
    callers.emplace_back([&] {
      start.arrive_and_wait();
      const bool admitted = AcquireHttpConnection(count, 4);
      if (admitted) successes.fetch_add(1);
      acquired.arrive_and_wait();  // No release until every attempt finished.
      if (admitted) count.fetch_sub(1);
    });
  }
  for (auto& caller : callers) caller.join();
  Q4T_CHECK(successes.load() == 4 && count.load() == 0);
  for (int i = 0; i < 4; ++i) Q4T_CHECK(AcquireHttpConnection(count, 4));
  Q4T_CHECK(!AcquireHttpConnection(count, 4) && count.load() == 4);
  return true;
}

Q4T_TEST(http_valid_length_and_header_names) {
  std::string body;
  Q4T_CHECK(Read("POST /v1/chat/completions HTTP/1.1\r\nHost: local\r\n"
                 "cOnTeNt-LeNgTh: \t2 \r\nX-Content-Length: 99\r\n\r\n{}",
                 &body));
  Q4T_CHECK(body == "{}");
  Q4T_CHECK(Read("GET /healthz HTTP/1.0\r\n\r\n", &body));
  Q4T_CHECK(body.empty());
  Q4T_CHECK(Read("POST / HTTP/1.1\r\nHost: local\r\n"
                 "X-Content-Length: 2\r\n\r\n{}", &body));
  Q4T_CHECK(body.empty());  // Unknown field must not become framing.
  return true;
}

Q4T_TEST(http_rejects_duplicate_or_empty_authorization) {
  std::string body;
  for (const char* fields : {
           "Authorization:\r\n",
           "Authorization: Bearer first\r\naUtHoRiZaTiOn: Bearer second\r\n"}) {
    Q4T_CHECK(!Read(std::string("GET /v1/models HTTP/1.1\r\nHost: local\r\n") +
                     fields + "\r\n", &body));
  }
  return true;
}

Q4T_TEST(http_rejects_ambiguous_framing) {
  std::string body;
  for (const char* fields : {
           "Content-Length: 2junk", "Content-Length: +2",
           "Content-Length: -2", "Content-Length: 2,2",
           "Content-Length: 99999999999999999999999999999999",
           "Content-Length: 16777217", "Content-Length:",
           "Content-Length: 2\r\nContent-Length: 99",
           "Content-Length: 2\r\nContent-Length: 2",
           "Transfer-Encoding: chunked",
           "Content-Length: 2\r\nTransfer-Encoding: chunked",
           "Expect: unsupported", " Content-Length: 2",
           "Content-Length : 2", "BrokenHeader", "Host: second"}) {
    Q4T_CHECK(!Read(std::string("POST / HTTP/1.1\r\nHost: local\r\n") +
                       fields + "\r\n\r\n{}", &body));
  }
  Q4T_CHECK(!Read("POST / HTTP/1.1\r\nHost: local\r\n"
                  "Content-Length: 3\r\n\r\n{}", &body));
  return true;
}

Q4T_TEST(http_request_line_and_header_budget) {
  std::string body;
  for (const char* line : {"POST / HTTP/9", "POST  / HTTP/1.1",
                           "POST http://local/ HTTP/1.1", "POST /#x HTTP/1.1"})
    Q4T_CHECK(!Read(std::string(line) + "\r\nHost: local\r\n\r\n", &body));
  Q4T_CHECK(!Read("GET / HTTP/1.1\r\n\r\n", &body));
  const std::string prefix = "GET / HTTP/1.1\r\nHost: local\r\nX: ";
  Q4T_CHECK(Read(prefix + std::string(65536 - prefix.size() - 4, 'x') +
                    "\r\n\r\n", &body));
  Q4T_CHECK(!Read(prefix + std::string(65537 - prefix.size() - 4, 'x') +
                     "\r\n\r\n", &body));
  return true;
}

Q4T_TEST(http_body_capacity_and_trailing_bytes) {
  std::string body;
  const std::string data(16 * 1024 * 1024, 'x');
  Q4T_CHECK(Read("POST /v1/chat/completions HTTP/1.1\r\nHost: local\r\n"
                 "Content-Length: 16777216\r\n\r\n" + data, &body));
  Q4T_CHECK(body == data);
  Q4T_CHECK(Read("POST / HTTP/1.1\r\nHost: local\r\n"
                 "Content-Length: 2\r\n\r\n{}trailing", &body));
  Q4T_CHECK(body == "{}");  // Caller closes without dispatching another request.
  return true;
}

Q4T_TEST(http_application_inline_50m_preserves_original_decoded_bytes) {
  using namespace q4t::server;
  // Real 50,000,000-byte binary source; the document decoder is deliberately
  // outside this transport/acquisition test. Two source bytes need one pad.
  std::string encoded(4 * ((kFileInputBytes + 2) / 3), 'A');
  encoded.back() = '=';
  std::string payload =
      R"({"input":[{"role":"user","content":[{"type":"input_file",)"
      R"("filename":"capacity.bin","file_data":")" +
      encoded + R"("}]}]})";
  std::string body;
  Q4T_CHECK(
      Read("POST /v1/responses HTTP/1.1\r\nHost: local\r\n"
           "Content-Length: " +
               std::to_string(payload.size()) + "\r\n\r\n" + payload,
           &body));
  Q4T_CHECK(body == payload && body.size() < kChatBodyBytes);
  q4t::io::Json request;
  Q4T_CHECK(q4t::io::ParseJson(body, &request, true, kApplicationJsonLimits));
  const auto& part =
      request.GetArray("input")->array[0].GetArray("content")->array[0];
  FileInputSource source;
  Q4T_CHECK(
      ParseFileInputSource(part, FileInputProfile::kResponses, "input", &source)
          .ok());
  FileInputBudget budget;
  FileInputContent content;
  BinaryAccess access{
      "capacity",
      std::chrono::steady_clock::now() + std::chrono::seconds(30),
      {}};
  Q4T_CHECK(
      ReadLocalFileInput(nullptr, access, source, &budget, &content).ok());
  Q4T_CHECK(content.bytes == std::string(kFileInputBytes, '\0'));
  Q4T_CHECK(budget.used_bytes == kFileInputBytes && budget.used_files == 1);
  const auto bytes =
      std::span(reinterpret_cast<const uint8_t*>(content.bytes.data()),
                content.bytes.size());
  Q4T_CHECK(content.sha256 == q4t::trace::HexDigest(q4t::trace::Sha256(bytes)));
  // The nested tool-argument/schema JSON parser keeps its own 16 MiB bound.
  q4t::io::Json arguments;
  Q4T_CHECK(!q4t::io::ParseJson(body, &arguments, true, kSchemaJsonLimits));
  budget = {};
  budget.max_bytes = kFileInputBytes - 1;
  Q4T_CHECK(ReadLocalFileInput(nullptr, access, source, &budget, &content)
                .http_status == 413);
  Q4T_CHECK(content.bytes.empty());
  return true;
}

Q4T_TEST(http_application_ceiling_and_aggregate_keep_control_independent) {
  using namespace q4t::server;
  HttpBodyBudget budget(kAggregateChatBodyBytes),
      control(kCancelBodyBudgetBytes);
  {
    HttpBodyLease first(budget), second(budget), cancellation(control);
    Q4T_CHECK(first.Acquire(kChatBodyBytes) && second.Acquire(kChatBodyBytes));
    Q4T_CHECK(cancellation.Acquire(4096));
    for (const auto* route :
         {"/v1/chat/completions", "/v1/chat/preflight", "/v1/responses",
          "/v1/moderations",
          "/v1/responses/input_tokens", "/v1/responses/compact",
          "/v1/conversations", "/v1/conversations/conv_1/items"}) {
      for (const size_t size : {size_t{1}, kChatBodyBytes + 1}) {
        int fd[2];
        Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
        const auto wire = "POST " + std::string(route) +
                          " HTTP/1.1\r\nHost: local\r\nContent-Length: " +
                          std::to_string(size) + "\r\n\r\n";
        send(fd[0], wire.data(), wire.size(), MSG_NOSIGNAL);
        HttpBodyLease lease(budget);
        HttpRequestHeaders headers;
        std::string method, path, body;
        int status = 0;
        const bool ok = ReadHttpRequest(fd[1], &method, &path, &body, 100,
                                        &lease, &status, &headers);
        close(fd[0]);
        close(fd[1]);
        Q4T_CHECK(!ok && status == (size == 1 ? 503 : 413));
        Q4T_CHECK(body.empty() && budget.Used() == kAggregateChatBodyBytes);
      }
    }
    Q4T_CHECK(control.Used() == 4096);
  }
  Q4T_CHECK(budget.Used() == 0 && control.Used() == 0);
  return true;
}

Q4T_TEST(http_preflight_body_uses_shared_chat_reservation) {
  using namespace q4t::server;
  std::string body;
  Q4T_CHECK(Read("POST /v1/chat/preflight HTTP/1.1\r\nHost: local\r\n"
                 "Content-Length: 5000\r\n\r\n" + std::string(5000, 'x'), &body));
  Q4T_CHECK(body.size() == 5000);
  HttpBodyBudget budget(8);
  HttpBodyLease chat(budget);
  Q4T_CHECK(chat.Acquire(8));
  int fd[2];
  Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
  const std::string wire = "POST /v1/chat/preflight HTTP/1.1\r\nHost: local\r\n"
                           "Content-Length: 1\r\n\r\n";
  Q4T_CHECK(send(fd[0], wire.data(), wire.size(), MSG_NOSIGNAL) > 0);
  std::string method, path;
  HttpBodyLease preflight(budget);
  int status = 400;
  const bool ok = ReadHttpRequest(fd[1], &method, &path, &body, 100,
                                   &preflight, &status);
  close(fd[0]);
  close(fd[1]);
  Q4T_CHECK(!ok && status == 503 && budget.Used() == 8);
  return true;
}

Q4T_TEST(http_application_body_crosses_small_limit_and_charges_whole_blocks) {
  using namespace q4t::server;
  constexpr size_t small = 64U << 10, block = 1U << 20;
  static uint64_t available;
  static int samples;
  available = 0;
  samples = 0;
  OptionalMemoryBudget shared([](uint64_t total) {
    ++samples;
    return total <= available;
  });
  HttpBodyBudget budget(2 * block + 17, shared,
                        HttpBodyBudget::Policy::kApplication);
  {
    HttpBodyLease body(budget);
    Q4T_CHECK(body.Acquire(small) && !samples && !shared.Used());
    Q4T_CHECK(!body.GrowTo(small + 1) && samples == 1);
    Q4T_CHECK(budget.Used() == small && !shared.Used());
    available = OptionalMemoryBudget::kMargin + block;
    Q4T_CHECK(body.GrowTo(small + 1) && shared.Used() == block);
    Q4T_CHECK(budget.Used() == small + 1 && samples == 2);
    for (size_t size = small + 2; size < block; size += 4093)
      Q4T_CHECK(body.GrowTo(size));
    Q4T_CHECK(body.GrowTo(block) && samples == 2);
    Q4T_CHECK(!body.GrowTo(block + 1) && shared.Used() == block);
    Q4T_CHECK(budget.Used() == block && samples == 3);
    available += block + 17;
    Q4T_CHECK(body.GrowTo(2 * block + 1));
    Q4T_CHECK(shared.Used() == 2 * block + 17);
    Q4T_CHECK(!body.GrowTo(std::numeric_limits<size_t>::max()));
    Q4T_CHECK(!body.GrowTo(0) && !body.Acquire(1));
  }
  Q4T_CHECK(!shared.Used() && !budget.Used());
  return true;
}

Q4T_TEST(http_application_buffer_tracks_storage_and_replacement_separately) {
  using namespace q4t::server;
  constexpr size_t block = 1U << 20;
  static uint64_t available;
  static uint64_t largest;
  available = 3 * block;
  largest = 0;
  OptionalMemoryBudget shared([](uint64_t total) {
    const auto amount = total - OptionalMemoryBudget::kMargin;
    largest = std::max(largest, amount);
    return amount <= available;
  });
  HttpBodyBudget budget(8 * block, shared, HttpBodyBudget::Policy::kApplication);
  {
    HttpBodyLease fixed(budget);
    std::string body;
    Q4T_CHECK(fixed.PrepareBuffer(2 * block + 1, 8 * block, false, &body));
    Q4T_CHECK(body.empty() && body.capacity() >= 2 * block + 1 &&
              body.capacity() <= shared.Used() && shared.Used() == 3 * block);
    Q4T_CHECK(budget.Used() == 2 * block + 1);
  }
  Q4T_CHECK(!budget.Used() && !shared.Used());
  {
    HttpBodyLease chunks(budget);
    std::string body;
    Q4T_CHECK(chunks.PrepareBuffer(2 * block, 8 * block, true, &body));
    body.assign(2 * block, 'a');
    const auto* previous = body.data();
    Q4T_CHECK(!chunks.PrepareBuffer(2 * block + 1, 8 * block, true, &body));
    Q4T_CHECK(largest == 6 * block && shared.Used() == 2 * block &&
              budget.Used() == 2 * block && body.data() == previous);
    available = 6 * block;
    Q4T_CHECK(chunks.PrepareBuffer(2 * block + 1, 8 * block, true, &body));
    Q4T_CHECK(body == std::string(2 * block, 'a') &&
              budget.Used() == 2 * block + 1 && shared.Used() == 4 * block &&
              body.capacity() <= shared.Used());
    body.push_back('b');
    // The next chunk fits the storage already charged. The local budget
    // still counts the additional byte, and no extra observation is needed.
    available = 0;
    Q4T_CHECK(chunks.PrepareBuffer(2 * block + 2, 8 * block, true, &body));
    Q4T_CHECK(shared.Used() == 4 * block && budget.Used() == 2 * block + 2);
  }
  Q4T_CHECK(!budget.Used() && !shared.Used());
  return true;
}

Q4T_TEST(http_application_buffer_respects_small_and_route_boundaries) {
  using namespace q4t::server;
  constexpr size_t small = 64U << 10;
  OptionalMemoryBudget shared([](uint64_t) { return true; });
  HttpBodyBudget budget(2U << 20, shared, HttpBodyBudget::Policy::kApplication);
  {
    HttpBodyLease lease(budget);
    std::string body;
    body.reserve(1U << 20);
    Q4T_CHECK(lease.PrepareBuffer(50000, small + 1, true, &body));
    body.assign(50000, 'x');
    Q4T_CHECK(lease.PrepareBuffer(small, small + 1, true, &body));
    Q4T_CHECK(!shared.Used() && body.capacity() <= small);
    body.resize(small, 'x');
    Q4T_CHECK(lease.PrepareBuffer(small + 1, small + 1, true, &body));
    Q4T_CHECK(body.capacity() == small + 1 && shared.Used() == 1U << 20);
    Q4T_CHECK(!lease.PrepareBuffer(small + 2, small + 1, true, &body));
    Q4T_CHECK(!lease.PrepareBuffer(small, small + 1, true, &body));
    Q4T_CHECK(budget.Used() == small + 1 && body == std::string(small, 'x'));
  }
  Q4T_CHECK(!budget.Used() && !shared.Used());
  return true;
}

Q4T_TEST(http_application_body_and_worker_share_capacity_in_both_orders) {
  using namespace q4t::server;
  constexpr size_t block = 1U << 20;
  OptionalMemoryBudget shared([](uint64_t total) {
    return total <= OptionalMemoryBudget::kMargin + 2 * block;
  });
  HttpBodyBudget budget(kAggregateChatBodyBytes, shared,
                        HttpBodyBudget::Policy::kApplication);
  HttpBodyBudget control(kCancelBodyBudgetBytes);
  {
    OptionalMemoryLease worker(shared);
    HttpBodyLease request(budget), plain(budget), cancel(budget);
    Q4T_CHECK(worker.Acquire(block + 1));
    Q4T_CHECK(!request.Acquire(block) && !budget.Used());
    Q4T_CHECK(plain.Acquire(1024));
    Q4T_CHECK(cancel.SelectBudget(control) && cancel.Acquire(4096));
    Q4T_CHECK(shared.Used() == block + 1 && budget.Used() == 1024);
  }
  {
    HttpBodyLease request(budget);
    OptionalMemoryLease worker(shared);
    Q4T_CHECK(request.Acquire(block));
    Q4T_CHECK(!worker.Acquire(block + 1) && worker.Acquire(block));
    Q4T_CHECK(shared.Used() == 2 * block);
  }
  Q4T_CHECK(!shared.Used() && !budget.Used() && !control.Used());
  return true;
}

Q4T_TEST(http_large_json_refusal_after_framing_preserves_wire_reservation) {
  using namespace q4t::server;
  constexpr size_t block = 1U << 20;
  for (bool chunked : {false, true}) {
    for (bool unavailable : {false, true}) {
      static bool fail_observation;
      fail_observation = unavailable;
      OptionalMemoryBudget shared([](uint64_t total) {
        if (total <= OptionalMemoryBudget::kMargin + block) return true;
        if (fail_observation) throw std::bad_alloc();
        return false;
      });
      HttpBodyBudget budget(block, shared, HttpBodyBudget::Policy::kApplication);
      std::string payload(65537, ' ');
      payload.replace(0, 2, "{}");
      std::string wire = "POST /v1/responses HTTP/1.1\r\nHost: test\r\n";
      wire += chunked ? "Transfer-Encoding: chunked\r\n\r\n10001\r\n"
                      : "Content-Length: 65537\r\n\r\n";
      wire += payload;
      if (chunked) wire += "\r\n0\r\nX-End: done\r\n\r\n";
      std::string_view unread(wire);
      auto receive = [&](void* buf, size_t len, auto) -> ssize_t {
        const auto n = unread.copy(static_cast<char*>(buf), len);
        unread.remove_prefix(n);
        return n;
      };
      {
        HttpBodyLease lease(budget);
        std::string method, path, body;
        HttpRequestHeaders headers;
        int status = 0;
        Q4T_CHECK(!ReadHttpRequest(-1, &method, &path, &body, 1000, &lease,
                                   &status, &headers, {}, receive));
        Q4T_CHECK(unread.empty() && body == payload);
        Q4T_CHECK(headers.trailers.size() == (chunked ? 1U : 0U));
        Q4T_CHECK(status == 503 && headers.error_param == "body");
        Q4T_CHECK(headers.error_code == "body_capacity_exhausted");
        Q4T_CHECK(headers.failure == HttpReceiveFailure::kBodyCapacity);
        Q4T_CHECK(budget.Used() == body.size() && shared.Used() == block);
      }
      Q4T_CHECK(!budget.Used() && !shared.Used());
    }
  }
  return true;
}

Q4T_TEST(http_json_counts_tokens_without_counting_escaped_string_syntax) {
  using namespace q4t::server;
  constexpr size_t block = 1U << 20;
  OptionalMemoryBudget shared([](uint64_t total) {
    return total <= OptionalMemoryBudget::kMargin + 2 * block;
  });
  HttpBodyBudget budget(block, shared, HttpBodyBudget::Policy::kApplication);
  std::string text = "\"";
  while (text.size() <= 65536) text += R"(\":,{}[\\])";
  text += '"';
  q4t::io::Json json;
  Q4T_CHECK(ParseJson(text, &json, true, kApplicationJsonLimits).ok());
  {
    HttpBodyLease lease(budget);
    Q4T_CHECK(lease.Acquire(text.size()));
    Q4T_CHECK(lease.ReserveJson("/v1/chat/preflight", text));
    const auto charged = shared.Used();
    Q4T_CHECK(charged > block + text.size() && charged < 2 * block);
    Q4T_CHECK(!lease.ReserveJson("/v1/chat/preflight", text));
    Q4T_CHECK(shared.Used() == charged && budget.Used() == text.size());
    OptionalMemoryLease loader(shared);
    Q4T_CHECK(!loader.Acquire(block));
  }
  std::string tokens = "[0";
  while (tokens.size() < text.size()) tokens += ",0";
  tokens += ']';
  {
    HttpBodyLease lease(budget);
    Q4T_CHECK(lease.Acquire(tokens.size()));
    Q4T_CHECK(!lease.ReserveJson("/v1/embeddings", tokens));
    Q4T_CHECK(shared.Used() == block && budget.Used() == tokens.size());
  }
  Q4T_CHECK(!shared.Used() && !budget.Used());
  return true;
}

Q4T_TEST(http_json_workspace_obeys_route_value_caps_and_control_lanes) {
  using namespace q4t::server;
  constexpr size_t block = 1U << 20;
  OptionalMemoryBudget shared([](uint64_t) { return true; });
  HttpBodyBudget budget(2 * block, shared, HttpBodyBudget::Policy::kApplication);
  std::string tokens = "[1";
  for (int i = 1; i < 400001; ++i) tokens += ",1";
  tokens += ']';
  const auto reserved = [&](std::string_view path) -> uint64_t {
    HttpBodyLease lease(budget);
    if (!lease.Acquire(tokens.size()) || !lease.ReserveJson(path, tokens))
      return 0;
    return shared.Used();
  };
  const auto chat = reserved("/v1/chat/completions");
  const auto embedding = reserved("/v1/embeddings");
  const auto completion = reserved("/v1/completions");
  Q4T_CHECK(chat > block && chat < embedding && embedding < completion);
  Q4T_CHECK(completion > block + 400001 * sizeof(q4t::io::Json));
  Q4T_CHECK(!shared.Used() && !budget.Used());
  OptionalMemoryBudget unknown([](uint64_t) -> bool { std::abort(); });
  HttpBodyBudget app(block, unknown, HttpBodyBudget::Policy::kApplication);
  HttpBodyBudget control(block);
  HttpBodyLease small(app), cancel(app);
  Q4T_CHECK(small.Acquire(65536));
  Q4T_CHECK(small.ReserveJson("/v1/completions", std::string(65536, '0')));
  Q4T_CHECK(cancel.SelectBudget(control) && cancel.Acquire(tokens.size()));
  Q4T_CHECK(cancel.ReserveJson("/v1/requests/cancel", tokens));
  Q4T_CHECK(control.Used() == tokens.size() && !unknown.Used());
  return true;
}

Q4T_TEST(http_small_json_exemption_accounts_for_expansion_and_frame_copy) {
  using namespace q4t::server;
  constexpr size_t block = 1U << 20;
  constexpr size_t member = sizeof(std::pair<std::string, q4t::io::Json>);
  // [1,1,...] has n+1 estimated values and n+1 non-separator bytes.
  constexpr size_t n = block / (4 * member + 4) - 1;
  std::string tokens = "[1";
  for (size_t i = 1; i < n; ++i) tokens += ",1";
  tokens += ']';
  OptionalMemoryBudget denied([](uint64_t) { return false; });
  HttpBodyBudget budget(block, denied, HttpBodyBudget::Policy::kApplication);
  {
    std::optional<OptionalMemoryLease> workspace;
    Q4T_CHECK(budget.ReserveJsonWorkspace(tokens, 65536, workspace));
    Q4T_CHECK(!workspace);
    Q4T_CHECK(!budget.ReserveJsonWorkspace(tokens, 65536, workspace, true));
  }
  tokens.insert(tokens.size() - 1, ",1");
  {
    HttpBodyLease lease(budget);
    Q4T_CHECK(lease.Acquire(tokens.size()));
    Q4T_CHECK(!lease.ReserveJson("/v1/embeddings", tokens));
    Q4T_CHECK(!denied.Used() && budget.Used() == tokens.size());
  }
  // Punctuation inside strings must not make a small text query depend
  // on the optional observer, even at the exact 64 KiB wire boundary.
  std::string text = "\"";
  while (text.size() < 65525) text += R"(\":,{}[\\])";
  text.resize(65535, 'x');
  text += '"';
  q4t::io::Json decoded;
  Q4T_CHECK(ParseJson(text, &decoded, true, kApplicationJsonLimits).ok());
  HttpBodyLease plain(budget);
  Q4T_CHECK(plain.Acquire(text.size()) &&
            plain.ReserveJson("/v1/chat/completions", text));
  Q4T_CHECK(!denied.Used());
  return true;
}

Q4T_TEST(http_dense_small_json_shares_live_workspace_and_releases_on_exit) {
  using namespace q4t::server;
  constexpr size_t block = 1U << 20;
  OptionalMemoryBudget shared([](uint64_t bytes) {
    return bytes <= OptionalMemoryBudget::kMargin + 2 * block;
  });
  HttpBodyBudget budget(block, shared, HttpBodyBudget::Policy::kApplication);
  std::string payload = R"({"input":[1)";
  for (size_t i = 1; i < 3000; ++i) payload += ",1";
  payload += "]}";
  Q4T_CHECK(payload.size() < 65536);
  const auto receive = [&](bool chunked, bool allowed) {
    std::string wire = "POST /v1/embeddings HTTP/1.1\r\nHost: test\r\n";
    if (chunked) {
      char size[32];
      std::snprintf(size, sizeof(size), "%zx", payload.size());
      wire += "Transfer-Encoding: chunked\r\n\r\n";
      wire += std::string(size) + "\r\n" + payload + "\r\n0\r\n\r\n";
    } else {
      wire += "Content-Length: " + std::to_string(payload.size()) +
              "\r\n\r\n" + payload;
    }
    std::string_view source(wire);
    auto read = [&](void* buf, size_t len, auto) -> ssize_t {
      const auto n = source.copy(static_cast<char*>(buf), len);
      source.remove_prefix(n);
      return n;
    };
    HttpBodyLease lease(budget);
    std::string method, path, body;
    HttpRequestHeaders headers;
    int status = 0;
    const bool ok = ReadHttpRequest(-1, &method, &path, &body, 1000, &lease,
                                    &status, &headers, {}, read);
    return ok == allowed && source.empty() && body == payload &&
           (ok || (status == 503 && headers.error_param == "body" &&
                   headers.error_code == "body_capacity_exhausted"));
  };
  {
    HttpBodyLease first(budget);
    Q4T_CHECK(first.Acquire(payload.size()) &&
              first.ReserveJson("/v1/embeddings", payload));
    const auto held = shared.Used();
    Q4T_CHECK(held > block && held < 2 * block);
    Q4T_CHECK(receive(false, false) && receive(true, false));
    Q4T_CHECK(shared.Used() == held && budget.Used() == payload.size());
  }
  Q4T_CHECK(receive(false, true) && receive(true, true));
  Q4T_CHECK(!shared.Used() && !budget.Used());
  return true;
}

Q4T_TEST(http_concurrent_json_parsers_share_one_live_reservation_limit) {
  using namespace q4t::server;
  constexpr size_t block = 1U << 20;
  static std::barrier sampled(2);
  OptionalMemoryBudget shared([](uint64_t total) {
    thread_local bool first = true;
    const auto extra = total - OptionalMemoryBudget::kMargin;
    if (extra > 2 * block && first) {
      first = false;
      sampled.arrive_and_wait();
    }
    return extra <= 2 * block + 400000;
  });
  HttpBodyBudget budget(block, shared, HttpBodyBudget::Policy::kApplication);
  const std::string body = '"' + std::string(80000, 'a') + '"';
  std::barrier received(2), held(3), release(3);
  std::atomic<int> accepted{0};
  const auto parse = [&] {
    HttpBodyLease lease(budget);
    const auto ok = lease.Acquire(body.size());
    received.arrive_and_wait();
    if (ok && lease.ReserveJson("/v1/chat/completions", body)) ++accepted;
    held.arrive_and_wait();
    release.arrive_and_wait();
  };
  std::thread a(parse), b(parse);
  held.arrive_and_wait();
  const auto wire = budget.Used(), live = shared.Used();
  release.arrive_and_wait();
  a.join();
  b.join();
  Q4T_CHECK(accepted == 1 && wire == body.size() * 2);
  Q4T_CHECK(live > 2 * block && live <= 2 * block + 400000);
  Q4T_CHECK(!shared.Used() && !budget.Used());
  return true;
}

Q4T_TEST(http_application_body_denial_precedes_payload_and_continue) {
  using namespace q4t::server;
  OptionalMemoryBudget shared([](uint64_t) -> bool { throw std::bad_alloc(); });
  HttpBodyBudget budget(kAggregateChatBodyBytes, shared,
                        HttpBodyBudget::Policy::kApplication);
  for (const bool chunked : {false, true}) {
    for (const bool streaming : {false, true}) {
      std::string wire = "POST /v1/chat/completions HTTP/1.1\r\nHost: test\r\n"
                         "Expect: 100-continue\r\n";
      wire += chunked ? "Transfer-Encoding: chunked\r\n\r\n10001\r\n"
                      : "Content-Length: 65537\r\n\r\n";
      std::string method, path, body;
      int code = 0, reads = 0, interim = 0, calls = 0;
      HttpRequestHeaders headers;
      HttpBodyLease lease(budget);
      HttpBodyStream stream;
      stream.max_bytes = stream.reservation_bytes = 1U << 20;
      stream.consume = [&](auto, auto) { ++calls; return true; };
      const auto receive = [&](void* buf, size_t len, auto) -> ssize_t {
        if (++reads != 1 || len < wire.size()) return 0;
        wire.copy(static_cast<char*>(buf), wire.size());
        return wire.size();
      };
      const auto accept = [&](auto) { ++interim; return true; };
      Q4T_CHECK(!ReadHttpRequest(-1, &method, &path, &body, 1000, &lease,
                                &code, &headers, {}, receive, nullptr, accept,
                                streaming ? &stream : nullptr));
      Q4T_CHECK(code == 503 && headers.error_code == "body_capacity_exhausted");
      Q4T_CHECK(headers.failure == HttpReceiveFailure::kBodyCapacity);
      Q4T_CHECK(!calls && body.empty() && reads == 1);
      // A buffered chunk's length is unknown before the interim response.
      Q4T_CHECK(interim == (chunked && !streaming));
      Q4T_CHECK(!budget.Used() && !shared.Used());
    }
  }
  return true;
}

Q4T_TEST(http_body_dynamic_aggregate_growth_and_release) {
  using namespace q4t::server;
  static std::atomic<size_t> available;
  available = 10;
  OptionalMemoryBudget shared([](uint64_t total) {
    return total - OptionalMemoryBudget::kMargin <= available;
  });
  HttpBodyBudget budget(12, shared);
  HttpBodyBudget ordinary(12);
  HttpBodyLease first(budget), independent(ordinary);
  Q4T_CHECK(first.Acquire(4));
  {
    HttpBodyLease second(budget);
    Q4T_CHECK(!second.Acquire(7) && budget.Used() == 4);
    Q4T_CHECK(second.Acquire(6) && budget.Used() == 10);
    available = 0;
    Q4T_CHECK(first.GrowTo(4) && !first.GrowTo(5));
    Q4T_CHECK(budget.Used() == 10 && independent.Acquire(12));
  }
  Q4T_CHECK(budget.Used() == 4 && !first.GrowTo(5));
  available = std::numeric_limits<size_t>::max();
  Q4T_CHECK(!first.GrowTo(13) && first.GrowTo(12));
  Q4T_CHECK(!budget.Acquire(available) && budget.Used() == 12);
  return true;
}

Q4T_TEST(http_body_concurrent_observation_rechecks_new_total) {
  using namespace q4t::server;
  // Both contenders first sample the same empty budget. Keep the winner
  // alive until the losing observer has checked the new total.
  static std::barrier observed(2);
  static std::atomic<bool> retried;
  retried = false;
  OptionalMemoryBudget shared([](uint64_t total) {
    thread_local bool first = true;
    if (first) {
      first = false;
      observed.arrive_and_wait();
    }
    if (total == OptionalMemoryBudget::kMargin + 12) retried = true;
    return total <= OptionalMemoryBudget::kMargin + 8;
  });
  HttpBodyBudget budget(16, shared);
  std::barrier held(3), release(3);
  std::atomic<int> admitted{0};
  const auto connect = [&] {
    HttpBodyLease lease(budget);
    if (lease.Acquire(6)) ++admitted;
    held.arrive_and_wait();
    release.arrive_and_wait();
  };
  std::thread a(connect), b(connect);
  held.arrive_and_wait();
  const auto in_use = budget.Used();
  release.arrive_and_wait();
  a.join();
  b.join();
  Q4T_CHECK(retried && admitted == 1 && in_use == 6);
  Q4T_CHECK(budget.Used() == 0 && shared.Used() == 0);
  return true;
}

Q4T_TEST(http_realtime_and_loader_cannot_spend_the_same_headroom) {
  using namespace q4t::server;
  static std::barrier sampled(2);
  static std::atomic<int> observations;
  observations = 0;
  OptionalMemoryBudget shared([](uint64_t total) {
    if (++observations <= 2) sampled.arrive_and_wait();
    return total <= OptionalMemoryBudget::kMargin + 9;
  });
  HttpBodyBudget realtime(20, shared);
  HttpBodyLease socket(realtime);
  OptionalMemoryLease loading(shared);
  bool connected = false, started = false;
  std::thread a([&] { connected = socket.Acquire(4); });
  std::thread b([&] { started = loading.Acquire(6); });
  a.join();
  b.join();
  Q4T_CHECK(connected != started && observations == 3);
  Q4T_CHECK(realtime.Used() == (connected ? 4u : 0u));
  Q4T_CHECK(shared.Used() == (connected ? 4u : 6u));
  return true;
}

Q4T_TEST(http_live_workers_share_session_and_optional_model_headroom) {
  using namespace q4t::server;
  constexpr auto media = kLiveMediaAddressSpace;
  constexpr auto dial = media + kSipSignalingAddressSpace;
  constexpr auto margin = OptionalMemoryBudget::kMargin;
  auto shared = std::make_shared<OptionalMemoryBudget>([](uint64_t bytes) {
    return bytes <= dial + margin + 64;
  });
  HttpBodyBudget realtime(512, *shared);
  HttpBodyLease connection(realtime);
  Q4T_CHECK(connection.Acquire(64));
  Q4T_CHECK(!OptionalMemoryLease::ReserveWorkers(shared, 0));
  Q4T_CHECK(!OptionalMemoryLease::ReserveWorkers({}, dial));
  auto workers = OptionalMemoryLease::ReserveWorkers(shared, dial);
  Q4T_CHECK(workers && shared->Used() == dial + 64);
  Q4T_CHECK(!connection.GrowTo(65) && realtime.Used() == 64);
  OptionalMemoryLease loading(*shared);
  Q4T_CHECK(!loading.AcquireExact(1));
  auto signaling = workers;
  workers.reset();
  Q4T_CHECK(!loading.Acquire(1));
  signaling.reset();
  Q4T_CHECK(loading.Acquire(kSipSignalingAddressSpace + 1));
  Q4T_CHECK(!OptionalMemoryLease::ReserveWorkers(shared, media));
  Q4T_CHECK(shared->Used() == kSipSignalingAddressSpace + 65);
  return true;
}

Q4T_TEST(http_live_worker_and_weight_race_has_one_winner) {
  using namespace q4t::server;
  static std::barrier pause(2);
  static std::atomic<int> samples;
  samples = 0;
  auto shared = std::make_shared<OptionalMemoryBudget>([](uint64_t bytes) {
    if (++samples <= 2) pause.arrive_and_wait();
    return bytes <= kLiveMediaAddressSpace + OptionalMemoryBudget::kMargin;
  });
  LiveWorkerReservation media;
  OptionalMemoryLease loading(shared);
  bool loaded = false;
  std::thread a([&] {
    media = OptionalMemoryLease::ReserveWorkers(shared, kLiveMediaAddressSpace);
  });
  std::thread b([&] { loaded = loading.Acquire(kLiveMediaAddressSpace); });
  a.join();
  b.join();
  Q4T_CHECK(bool(media) != loaded && samples == 3);
  Q4T_CHECK(shared->Used() == kLiveMediaAddressSpace);
  return true;
}

Q4T_TEST(http_realtime_rechecks_after_a_load_finishes_during_observation) {
  using namespace q4t::server;
  static std::barrier pause(2);
  static std::atomic<int> calls;
  static std::atomic<uint64_t> available;
  constexpr auto margin = OptionalMemoryBudget::kMargin;
  available = margin + 10;
  calls = 0;
  OptionalMemoryBudget shared([](uint64_t bytes) {
    const bool fits = bytes <= available;
    if (++calls == 1) {
      pause.arrive_and_wait();
      pause.arrive_and_wait();
    }
    return fits;
  });
  HttpBodyBudget realtime(20, shared);
  HttpBodyLease socket(realtime);
  bool connected = false;
  std::thread client([&] { connected = socket.Acquire(5); });
  pause.arrive_and_wait();
  bool loaded = false;
  {
    OptionalMemoryLease weights(shared);
    loaded = weights.Acquire(6);
    available -= 6;  // The weights stay resident after the lease ends.
  }
  pause.arrive_and_wait();
  client.join();
  Q4T_CHECK(loaded && !connected && calls == 3);
  Q4T_CHECK(realtime.Used() == 0 && shared.Used() == 0);
  Q4T_CHECK(socket.Acquire(4) && shared.Used() == 4);
  return true;
}

Q4T_TEST(http_upload_rechecks_after_metadata_lease_expires) {
  using namespace q4t::server;
  static std::barrier pause(2);
  static std::atomic<int> calls;
  static std::atomic<uint64_t> available;
  available = OptionalMemoryBudget::kMargin + 10;
  calls = 0;
  OptionalMemoryBudget shared([](uint64_t bytes) {
    const bool fits = bytes <= available;
    if (++calls == 3) {
      pause.arrive_and_wait();
      pause.arrive_and_wait();
    }
    return fits;
  });
  OptionalMemoryLease upload(shared);
  Q4T_CHECK(upload.Acquire(10));
  bool fits = false;
  std::thread reader;
  {
    OptionalMemoryLease metadata(shared);
    Q4T_CHECK(metadata.Acquire(0));
    reader = std::thread([&] { fits = upload.CheckStaging(10); });
    pause.arrive_and_wait();
    --available;
  }
  pause.arrive_and_wait();
  reader.join();
  Q4T_CHECK(!fits && calls == 4 && shared.Used() == 10);
  Q4T_CHECK(upload.CheckRemaining(9));
  return true;
}

Q4T_TEST(http_optional_rechecks_are_bounded_under_continuous_turnover) {
  using namespace q4t::server;
  static int observations;
  static OptionalMemoryBudget* changing;
  observations = 0;
  OptionalMemoryBudget shared([](uint64_t bytes) {
    if (bytes == OptionalMemoryBudget::kMargin + 4 && ++observations < 100) {
      OptionalMemoryLease transient(*changing);
      return transient.AcquireExact(1);
    }
    return true;
  });
  changing = &shared;
  HttpBodyBudget realtime(4, shared), control(4);
  HttpBodyLease socket(realtime), cancel(control);
  const bool admitted = socket.Acquire(4);
  changing = nullptr;
  Q4T_CHECK(!admitted && observations > 1 && observations < 100);
  Q4T_CHECK(shared.Used() == 0 && realtime.Used() == 0);
  Q4T_CHECK(cancel.Acquire(4) && socket.Acquire(3));
  return true;
}

Q4T_TEST(http_optional_growth_rollback_and_upload_recheck) {
  using namespace q4t::server;
  constexpr auto margin = OptionalMemoryBudget::kMargin;
  static uint64_t free;
  free = margin + 20;
  OptionalMemoryBudget shared([](uint64_t total) { return total <= free; });
  HttpBodyBudget realtime(20, shared);
  {
    HttpBodyLease socket(realtime);
    Q4T_CHECK(socket.Acquire(4) && socket.GrowTo(6));
    OptionalMemoryLease loading(shared);
    Q4T_CHECK(!loading.Acquire(15) && loading.Acquire(14));
    Q4T_CHECK(!loading.Acquire(0) && !socket.GrowTo(7));
    Q4T_CHECK(shared.Used() == 20 && realtime.Used() == 6);
    free = margin + 10;
    Q4T_CHECK(loading.CheckRemaining(4) && !loading.CheckRemaining(5));
    free = margin + 100;
    Q4T_CHECK(!loading.CheckRemaining(15) && shared.Used() == 20);
  }
  Q4T_CHECK(shared.Used() == 0 && realtime.Used() == 0);
  OptionalMemoryLease retry(shared);
  Q4T_CHECK(retry.Acquire(100));
  return true;
}

Q4T_TEST(http_small_optional_claim_respects_existing_guard_only) {
  using namespace q4t::server;
  constexpr auto margin = OptionalMemoryBudget::kMargin;
  static uint64_t free;
  free = 12;
  OptionalMemoryBudget shared([](uint64_t total) { return total <= free; });
  OptionalMemoryLease vad(shared), small(shared);
  Q4T_CHECK(vad.AcquireExact(8) && !vad.CheckRemaining(0));
  {
    OptionalMemoryLease metadata(shared);
    Q4T_CHECK(!metadata.Acquire(0));
    free = margin + 8;
    Q4T_CHECK(metadata.Acquire(0) && !small.AcquireExact(1));
  }
  free = 12;
  Q4T_CHECK(small.AcquireExact(4) && shared.Used() == 12);
  return true;
}

Q4T_TEST(http_optional_observer_failure_and_overflow_leave_control_available) {
  using namespace q4t::server;
  constexpr auto maximum = std::numeric_limits<uint64_t>::max();
  static bool unavailable;
  unavailable = true;
  OptionalMemoryBudget shared([](uint64_t) {
    if (unavailable) throw std::bad_alloc();
    return true;
  });
  HttpBodyBudget realtime(20, shared), control(20);
  HttpBodyLease socket(realtime), cancel(control);
  OptionalMemoryLease loading(shared), extra(shared);
  Q4T_CHECK(!socket.Acquire(4) && !loading.Acquire(4) && cancel.Acquire(20));
  Q4T_CHECK(realtime.Used() == 0 && shared.Used() == 0);
  unavailable = false;
  Q4T_CHECK(!loading.Acquire(maximum) && loading.AcquireExact(maximum - 1));
  Q4T_CHECK(!extra.AcquireExact(2) && !socket.Acquire(1));
  Q4T_CHECK(realtime.Used() == 0 && shared.Used() == maximum - 1);
  return true;
}

Q4T_TEST(http_absolute_deadline_and_body_budget) {
  using namespace q4t::server;
  HttpBodyBudget budget(8);
  {
    HttpBodyLease a(budget), b(budget);
    Q4T_CHECK(a.Acquire(8));
    Q4T_CHECK(!b.Acquire(1));
    Q4T_CHECK(budget.Used() == 8);
  }
  Q4T_CHECK(budget.Used() == 0);
  for (bool body_phase : {false, true}) {
    int fd[2];
    Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
    std::thread writer([&] {
      const std::string prefix = body_phase ?
          "POST /v1/chat/completions HTTP/1.1\r\nHost: local\r\n"
          "Content-Length: 8\r\n\r\n" : "GET / HTTP/1.1\r\nX: ";
      send(fd[0], prefix.data(), prefix.size(), MSG_NOSIGNAL);
      for (int i = 0; i < 5; ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(30));
        if (send(fd[0], "x", 1, MSG_NOSIGNAL) < 0) break;
      }
    });
    std::string method, path, body;
    int status = 0;
    bool ok;
    {
      HttpBodyLease lease(budget);
      ok = ReadHttpRequest(fd[1], &method, &path, &body, 90, &lease, &status);
    }
    shutdown(fd[1], SHUT_RDWR);
    writer.join();
    close(fd[0]);
    close(fd[1]);
    Q4T_CHECK(!ok && status == 408 && budget.Used() == 0);
  }
  int fd[2];
  Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
  const std::string wire = "POST /v1/chat/completions HTTP/1.1\r\n"
                           "Host: local\r\nContent-Length: 9\r\n\r\n";
  send(fd[0], wire.data(), wire.size(), MSG_NOSIGNAL);
  std::string method, path, body;
  HttpBodyLease lease(budget);
  int status = 0;
  const bool ok = ReadHttpRequest(fd[1], &method, &path, &body, 1000,
                                   &lease, &status);
  close(fd[0]);
  close(fd[1]);
  Q4T_CHECK(!ok && status == 503 && budget.Used() == 0);
  return true;
}

Q4T_TEST(http_header_identity_and_pre_body_admission) {
  using namespace q4t::server;
  for (const auto& extra :
       {std::string("X-Request-Id: abc.1:trace\r\n"),
        std::string("X-Request-Id: abc\r\nx-request-id: abc\r\n"),
        std::string("X-Request-Id: bad id\r\n"),
        std::string("X-Request-Id: ") + std::string(129, 'x') + "\r\n",
        std::string("Content-Type: application/json\r\n")}) {
    int fd[2];
    Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
    const std::string wire =
        "POST /v1/chat/completions HTTP/1.1\r\nHost: t\r\n"
        "Content-Length: 8\r\nContent-Type: application/json\r\n" +
        extra + "\r\n";
    Q4T_CHECK(send(fd[0], wire.data(), wire.size(), MSG_NOSIGNAL) > 0);
    std::string method, path, body;
    HttpRequestHeaders headers;
    HttpBodyBudget budget(8);
    HttpBodyLease lease(budget);
    bool called = false;
    int status = 400;
    const bool ok = ReadHttpRequest(fd[1], &method, &path, &body, 200, &lease,
                                    &status, &headers, [&] {
                                      called = true;
                                      status = 503;
                                      return false;
                                    });
    close(fd[0]);
    close(fd[1]);
    Q4T_CHECK(!ok && body.empty() && budget.Used() == 0);
    if (extra.starts_with("X-Request-Id: abc.1")) {
      Q4T_CHECK(called && status == 503);
      Q4T_CHECK(headers.request_id == "abc.1:trace");
      Q4T_CHECK(headers.content_length == 8);
    } else {
      Q4T_CHECK(!called && status == 400 && !headers.error_param.empty());
    }
  }
  return true;
}

Q4T_TEST(http_moderations_uses_business_lane_and_normal_json_body_capacity) {
  using namespace q4t::server;
  Q4T_CHECK(ClassifyHttpConnection("POST", "/v1/moderations") ==
            HttpConnectionClass::kBusiness);
  const std::string payload = "{\"input\":\"" + std::string(8192, 'x') + "\"}";
  const std::string wire = "POST /v1/moderations HTTP/1.1\r\nHost: local\r\n"
                           "Content-Type: application/json\r\nContent-Length: " +
                           std::to_string(payload.size()) + "\r\n\r\n" + payload;
  std::string body;
  Q4T_CHECK(Read(wire, &body) && body == payload);
  return true;
}

Q4T_TEST(http_embeddings_uses_business_lane_and_normal_json_body_capacity) {
  using namespace q4t::server;
  Q4T_CHECK(ClassifyHttpConnection("POST", "/v1/embeddings") ==
            HttpConnectionClass::kBusiness);
  const std::string payload = "{\"model\":\"served\",\"input\":\"" +
                              std::string(8192, 'x') + "\"}";
  const std::string wire = "POST /v1/embeddings HTTP/1.1\r\nHost: local\r\n"
                           "Content-Type: application/json\r\nContent-Length: " +
                           std::to_string(payload.size()) + "\r\n\r\n" + payload;
  std::string body;
  Q4T_CHECK(Read(wire, &body) && body == payload);
  return true;
}

Q4T_TEST(http_voice_uploads_preserve_binary_fixed_and_chunked_bodies) {
  using namespace q4t::server;
  std::string payload(128 * 1024, 'x');
  payload[100] = '\0';
  for (auto path : {"/v1/audio/voices", "/v1/audio/voice_consents",
                    "/v1/audio/voice_consents/cons_a"}) {
    const auto prefix =
        "POST " + std::string(path) + " HTTP/1.1\r\nHost: local\r\n";
    std::string body;
    Q4T_CHECK(Read(prefix + "Content-Length: 131072\r\n\r\n" + payload, &body));
    Q4T_CHECK(body == payload);
    Q4T_CHECK(Read(prefix + "Transfer-Encoding: chunked\r\n\r\n20000\r\n" +
                       payload + "\r\n0\r\n\r\n",
                   &body));
    Q4T_CHECK(body == payload);
  }
  // Speech permits 4096 Unicode characters, not only 4096 wire bytes.
  std::string body;
  Q4T_CHECK(
      Read("POST /v1/audio/speech HTTP/1.1\r\nHost: local\r\nContent-Length: "
           "8192\r\n\r\n" +
               std::string(8192, 's'),
           &body));
  Q4T_CHECK(body.size() == 8192);
  return true;
}
Q4T_TEST(http_voice_body_limits_and_shared_admission_precede_upload) {
  using namespace q4t::server;
  for (auto path : {"/v1/audio/voices", "/v1/audio/voice_consents"}) {
    for (int mode : {0, 1, 2}) {
      int fd[2];
      Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
      const auto frame =
          mode == 0 ? "Content-Length: " + std::to_string(kVoiceFormBytes + 1) +
                          "\r\n\r\n"
          : mode == 1 ? "Transfer-Encoding: chunked\r\n\r\na10001\r\n"
                      : "Content-Length: 8192\r\n\r\n";
      const auto wire =
          "POST " + std::string(path) + " HTTP/1.1\r\nHost: local\r\n" + frame;
      Q4T_CHECK(send(fd[0], wire.data(), wire.size(), MSG_NOSIGNAL) ==
                static_cast<ssize_t>(wire.size()));
      HttpBodyBudget budget(8192);
      HttpBodyLease held(budget), incoming(budget);
      if (mode == 2) Q4T_CHECK(held.Acquire(1));
      HttpRequestHeaders headers;
      std::string method, target, body;
      int status = 0;
      const bool ok = ReadHttpRequest(fd[1], &method, &target, &body, 500,
                                      &incoming, &status, &headers);
      close(fd[0]);
      close(fd[1]);
      Q4T_CHECK(!ok && status == (mode == 2 ? 503 : 413) && body.empty());
      Q4T_CHECK(budget.Used() == (mode == 2 ? 1U : 0U));
    }
  }
  return true;
}
