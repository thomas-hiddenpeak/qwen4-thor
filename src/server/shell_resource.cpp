#include "q4t/server/shell_network.h"

#include <signal.h>

#include <algorithm>
#include <cstring>

#include "object_protocol.h"
#include "q4t/server/http_response.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/native_crypto.h"
#include "remote_http_internal.h"

namespace q4t::server {
namespace {
using namespace object_detail;
using Clock = std::chrono::steady_clock;
constexpr uint64_t kMaxFrameBytes = 8 * kShellResourceBytes;

ObjectReply Failed(GrammarFailure failure) {
  if (failure == GrammarFailure::kCancelled)
    return Error(499, "request_cancelled", "Shell resource read cancelled");
  if (failure == GrammarFailure::kTimeout)
    return Error(408, "request_deadline_exceeded",
                 "Shell resource read expired");
  return Error(503, "shell_resource_unavailable",
               "Shell resource reader unavailable");
}
bool ValidBearer(std::string_view text) {
  return text.size() <= 4096 && std::ranges::all_of(text, [](unsigned char c) {
           return c >= 33 && c <= 126;
         });
}

ObjectReply Read(const Json& request) {
  FileFetchOptions options;
  file_detail::Url url;
  const auto* fetch = request.Find("fetch");
  auto bearer = request.GetString("bearer");
  ScopeExit clear([&] { CryptoWipe(&bearer); });
  if (!fetch || !ParseFileFetchOptions(*fetch, &options).ok() ||
      options.allow_http || options.max_redirects || !ValidBearer(bearer) ||
      !file_detail::ParseUrl(request.GetString("url"), &url) || !url.tls ||
      !file_detail::AllowedUrl(url, options))
    return Failed(GrammarFailure::kWorker);
  file_detail::RemoteHeaders headers;
  if (!bearer.empty()) headers["Authorization"] = "Bearer " + bearer;
  std::unique_ptr<file_detail::RemoteHttp> response;
  auto result = file_detail::RemoteHttp::Open(
      url, options, "GET", headers, "", kShellResourceBytes,
      Clock::now() + std::chrono::milliseconds(options.timeout_ms), &response);
  for (auto& [key, value] : headers) CryptoWipe(&value);
  if (!result.ok() || response->Status() != 200) {
    auto failure = Error(502, "shell_resource_failed",
                         "Unable to read the configured resource");
    // Replaying the same tool request sends the same rejected credentials.
    if (result.ok() && response->Status() == 401)
      failure.value = Object({{"suppress_automatic_retry", Boolean(true)}});
    return failure;
  }
  std::string body;
  result = response->ReadAll(&body);
  if (!result.ok() || body.size() > kShellResourceBytes ||
      body.find('\0') != body.npos || detail::NormalizeUtf8(body) != body ||
      (!bearer.empty() && body.find(bearer) != body.npos)) {
    CryptoWipe(&body);
    return Error(502, "shell_resource_invalid", "Invalid shell text resource");
  }
  result.value = String(std::move(body));
  return result;
}
}  // namespace

ObjectReply ReadShellResource(const ShellNetworkPolicy& policy,
                              const BinaryAccess& access, std::string_view url,
                              std::string_view bearer) {
  auto allowed = AuthorizeShellResource(policy, access.scope, url);
  if (!allowed.ok()) return allowed;
  if (!ValidBearer(bearer))
    return Error(400, "shell_credential_invalid", "Invalid shell bearer");
  GrammarControl control;
  control.domain = IsolatedWorkerDomain::kFileFetch;
  control.cancelled = access.cancelled;
  control.compile_deadline = std::min(
      access.deadline,
      Clock::now() + std::chrono::milliseconds(policy.network.timeout_ms));
  if (access.cancelled && access.cancelled())
    return Failed(GrammarFailure::kCancelled);
  if (control.compile_deadline <= Clock::now())
    return Failed(GrammarFailure::kTimeout);
  std::unique_ptr<detail::GrammarProcess> process;
  GrammarFailure failure;
  if (!detail::GrammarProcess::Start("--shell-resource-worker", control,
                                     &process, &failure))
    return Failed(failure);
  auto wire =
      OutputJson(Object({{"url", String(policy.endpoint)},
                         {"fetch", file_detail::OptionsJson(policy.network)},
                         {"bearer", String(std::string(bearer))}}));
  ScopeExit clear([&] { CryptoWipe(&wire); });
  Frame frame{kVersion, 1, wire.size()};
  auto transfer = [&](void* data, size_t bytes, bool write) {
    return process->Transfer(data, bytes, write, control.compile_deadline,
                             access.cancelled);
  };
  if (wire.size() > kMaxFrameBytes || !transfer(&frame, sizeof(frame), true) ||
      !transfer(wire.data(), wire.size(), true) ||
      !transfer(&frame, sizeof(frame), false))
    return Failed(process->Failure());
  CryptoWipe(&wire);
  if (frame.version != kVersion || frame.sequence != 1 || !frame.bytes ||
      frame.bytes > kMaxFrameBytes)
    return Failed(GrammarFailure::kWorker);
  wire.resize(frame.bytes);
  if (!transfer(wire.data(), wire.size(), false))
    return Failed(process->Failure());
  Json reply;
  if (!Parse(wire, &reply)) return Failed(GrammarFailure::kWorker);
  auto result = DecodeReply(reply);
  if (result.ok() && (!result.value.IsString() ||
                      result.value.str.size() > kShellResourceBytes))
    return Failed(GrammarFailure::kWorker);
  return result;
}

int MaybeRunShellResourceWorker(int argc, char** argv) {
  if (argc < 2 || std::strcmp(argv[1], "--shell-resource-worker")) return -1;
  if (!detail::EnterGrammarWorker(argc, argv)) return 2;
  struct sigaction ignore {};
  ignore.sa_handler = SIG_IGN;
  sigemptyset(&ignore.sa_mask);
  if (sigaction(SIGPIPE, &ignore, nullptr)) return 2;
  try {
    Frame frame;
    if (!detail::WorkerTransfer(&frame, sizeof(frame), false) ||
        frame.version != kVersion || frame.sequence != 1 || !frame.bytes ||
        frame.bytes > kMaxFrameBytes)
      return 3;
    std::string wire(frame.bytes, '\0');
    Json request;
    if (!detail::WorkerTransfer(wire.data(), wire.size(), false) ||
        !Parse(wire, &request))
      return 3;
    CryptoWipe(&wire);
    auto result = Read(request);
    wire = OutputJson(WireReply(result));
    frame.bytes = wire.size();
    return frame.bytes <= kMaxFrameBytes &&
                   detail::WorkerTransfer(&frame, sizeof(frame), true) &&
                   detail::WorkerTransfer(wire.data(), wire.size(), true)
               ? 0
               : 3;
  } catch (...) {
    return 4;
  }
}
}  // namespace q4t::server
